from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.views import View

from .models import PatternRun, Report
from .services import has_source_data_changed, run_pattern_analysis


class ReportListView(LoginRequiredMixin, View):
    """Index of generated immutable investigation reports."""

    template_name = "reports/report_list.html"

    def get(self, request):
        reports = Report.objects.filter(user=request.user).order_by("-created_at", "-id")[:50]
        return render(
            request,
            self.template_name,
            {
                "reports": reports,
                "active_nav": "reports",
            },
        )


class ReportDetailView(LoginRequiredMixin, View):
    """Docket paper-mode view of a single investigation report."""

    template_name = "reports/report.html"

    def get(self, request, code: str):
        report = get_object_or_404(
            Report.objects.prefetch_related("findings"),
            code=code,
            user=request.user,
        )
        return render(
            request,
            self.template_name,
            {
                "report": report,
                "findings": report.findings.all(),
                "source_changed": has_source_data_changed(report),
                "reveal": request.GET.get("reveal") == "1",
                "auto_print": request.GET.get("print") == "1",
                "is_pdf": False,
                "active_nav": "reports",
            },
        )


class ReportPDFView(LoginRequiredMixin, View):
    """Export a Report as an A4 PDF via WeasyPrint, falling back to browser print."""

    def get(self, request, code: str):
        report = get_object_or_404(
            Report.objects.prefetch_related("findings"),
            code=code,
            user=request.user,
        )
        html_str = render_to_string(
            "reports/report.html",
            {
                "report": report,
                "findings": report.findings.all(),
                "source_changed": has_source_data_changed(report),
                "reveal": False,
                "auto_print": False,
                "is_pdf": True,
            },
            request=request,
        )
        try:
            from weasyprint import HTML

            pdf_bytes = HTML(
                string=html_str,
                base_url=request.build_absolute_uri("/"),
            ).write_pdf()
        except (ImportError, OSError):
            messages.info(
                request,
                "PDF renderer libraries are unavailable on this host; using print view.",
            )
            return redirect(f"/reports/{report.code}/?print=1")

        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{report.code}.pdf"'
        return response


class PatternSheetView(LoginRequiredMixin, View):
    """Cross-incident recurring lead-up patterns (Phase 4)."""

    template_name = "reports/patterns.html"

    def get(self, request):
        latest = PatternRun.objects.filter(user=request.user).first()
        if latest is None:
            latest = run_pattern_analysis(request.user)
        return render(
            request,
            self.template_name,
            {
                "run": latest,
                "active_nav": "patterns",
            },
        )

    def post(self, request):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account cannot queue custom pattern runs.")
            return redirect("reports:patterns")
        run_pattern_analysis(request.user)
        messages.success(request, "Pattern analysis refreshed.")
        return redirect("reports:patterns")

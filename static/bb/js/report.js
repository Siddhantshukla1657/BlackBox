const printBtn = document.getElementById("bb-report-print-btn");
if (printBtn) {
  printBtn.addEventListener("click", () => window.print());
}

const reportPage = document.getElementById("bb-report-page");
if (reportPage && reportPage.dataset.autoPrint === "true") {
  window.setTimeout(() => window.print(), 150);
}

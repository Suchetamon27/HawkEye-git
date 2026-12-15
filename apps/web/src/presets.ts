import type { IssueForm } from "./validation";

/**
 * Example inputs written for this demo (not taken from the dataset or its test split).
 * Clicking one sends it to the live API; nothing here is a stored prediction.
 */
export const PRESETS: { id: string; label: string; form: IssueForm }[] = [
  {
    id: "bug",
    label: "ERPNext bug",
    form: {
      repo: "frappe/erpnext",
      title: "Sales Invoice submit fails with ValidationError after upgrading to v15",
      body: [
        "### Steps to reproduce",
        "1. Create a Sales Invoice with two items",
        "2. Apply a pricing rule discount",
        "3. Click Submit",
        "",
        "### Expected behaviour",
        "The invoice is submitted.",
        "",
        "### Actual behaviour",
        "Submission fails and the grand total is shown as zero.",
        "",
        "```",
        "Traceback (most recent call last):",
        '  File "apps/erpnext/erpnext/controllers/taxes_and_totals.py", line 87, in calculate',
        "frappe.exceptions.ValidationError: Grand Total cannot be zero",
        "```",
        "",
        "ERPNext: v15.38.0",
        "Frappe Framework: v15.45.1",
      ].join("\n"),
    },
  },
  {
    id: "question",
    label: "Support question",
    form: {
      repo: "frappe/erpnext",
      title: "How to print invoice in ERPNext?",
      body: "Hello, I am new to ERPNext. How can I print a sales invoice with my company letterhead? Please help.",
    },
  },
  {
    id: "incomplete",
    label: "Incomplete bug report",
    form: {
      repo: "frappe/erpnext",
      title: "Payment Entry not working",
      body: "Payment entry is not working when I click on submit. Please fix this soon.",
    },
  },
  {
    id: "docs",
    label: "Frappe docs (domain shift)",
    form: {
      repo: "frappe/frappe",
      title: "Documentation for Workspace customization is outdated",
      body: "The documentation page on customizing a Workspace still shows the old sidebar. The screenshots and steps in the docs no longer match the current UI, so the guide is confusing for new users.",
    },
  },
];

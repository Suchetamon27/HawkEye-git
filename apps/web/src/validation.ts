export const REPO_PATTERN = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
export const ISSUE_URL_PATTERN = /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/issues\/[1-9]\d*\/?(?:[?#].*)?$/;

export interface IssueForm {
  repo: string;
  title: string;
  body: string;
}

export function validateRepo(repo: string): string | null {
  return REPO_PATTERN.test(repo.trim()) ? null : "Use the form owner/name, e.g. frappe/erpnext.";
}

export function validateForm(f: IssueForm): Record<string, string> {
  const errors: Record<string, string> = {};
  const repoError = validateRepo(f.repo);
  if (repoError) errors.repo = repoError;
  if (!f.title.trim()) errors.title = "Title is required.";
  else if (f.title.trim().length > 512) errors.title = "Title must be 512 characters or fewer.";
  if (f.body.length > 65_536) errors.body = "Body must be 65,536 characters or fewer.";
  return errors;
}

export function validateIssueUrl(url: string): string | null {
  if (!url.trim()) return "Paste a GitHub issue URL.";
  if (/\/pull\/\d+/.test(url)) return "That is a pull request URL; paste an issue URL.";
  return ISSUE_URL_PATTERN.test(url.trim()) ? null : "Expected https://github.com/owner/repo/issues/123.";
}

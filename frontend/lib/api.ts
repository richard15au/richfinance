const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type QueryParams = Record<string, string | undefined>;

// The copilot answers are educational only; the wording matches the backend prompt.
export const COPILOT_GUARDRAIL =
  "Educational budgeting insights only — not licensed financial, investment, or tax advice";

export function apiUrl(path: string): string {
  return new URL(path, API_URL).toString();
}

// FastAPI explains failures in `detail`; fall back to the status code.
async function apiError(response: Response, path: string): Promise<Error> {
  let message = `Request to ${path} failed with status ${response.status}`;

  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") message = body.detail;
  } catch {
    // Not a JSON error body: keep the status message.
  }

  return new Error(message);
}

async function fetchApi<T>(path: string, query: QueryParams = {}): Promise<T> {
  const url = new URL(path, API_URL);

  Object.entries(query).forEach(([key, value]) => {
    if (value) url.searchParams.set(key, value);
  });

  const response = await fetch(url.toString(), { cache: "no-store" });

  if (!response.ok) {
    throw await apiError(response, path);
  }

  return (await response.json()) as T;
}

async function postApi<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(apiUrl(path), {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (!response.ok) {
    throw await apiError(response, path);
  }

  // Some POST routes answer with no body.
  const text = await response.text();

  return (text ? JSON.parse(text) : undefined) as T;
}

export const getAccounts = () => fetchApi<Account[]>("/api/accounts");

export const getTransactions = ({
  accountId,
  start,
  end,
  category,
}: {
  accountId?: string;
  start?: string;
  end?: string;
  category?: string;
} = {}) =>
  fetchApi<Transaction[]>("/api/transactions", {
    account_id: accountId,
    start,
    end,
    category,
  });

export const getSpendingByCategory = ({
  start,
  end,
}: { start?: string; end?: string } = {}) =>
  fetchApi<CategoryTotal[]>("/api/spending/by-category", { start, end });

export const getBudgets = (month?: string) =>
  fetchApi<Budget[]>("/api/budgets", { month });

export const importTransactionsCsv = async ({
  file,
  accountId,
}: {
  file: File;
  accountId: string;
}): Promise<ImportAccepted> => {
  const path = "/api/transactions/import-csv";
  const form = new FormData();

  form.append("file", file);
  form.append("account_id", accountId);

  // No Content-Type header: the browser sets the multipart boundary itself.
  const response = await fetch(apiUrl(path), { method: "POST", body: form });

  if (!response.ok) {
    throw await apiError(response, path);
  }

  return (await response.json()) as ImportAccepted;
};

export const getReports = () => fetchApi<ArchivedReport[]>("/api/reports");

export const generateMonthlyReport = (month: string) =>
  postApi<ArchivedReport>("/api/reports/generate-monthly", { month });

export const getReportDownloadUrl = (id: number) =>
  apiUrl(`/api/reports/${id}/download`);

export const getAlerts = () => fetchApi<AlertItem[]>("/api/alerts");

export const scanAlerts = () => postApi<AlertItem[]>("/api/alerts/scan");

export const markAlertRead = (id: number) =>
  postApi<AlertItem>(`/api/alerts/${id}/read`);

const COPILOT_TOKEN_KEYS = ["token", "content", "text", "delta"];
const COPILOT_FINAL_EVENTS = ["final", "done", "end"];

function parseJsonObject(payload: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(payload);

    return parsed && typeof parsed === "object"
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

// One line of the copilot stream is an SSE frame (`data: {...}`), an ndjson
// event, or plain text; only token events carry text to show.
function readCopilotLine(line: string): {
  token: string;
  sessionId?: number;
} {
  const trimmed = line.trim();
  if (!trimmed) return { token: "" };

  const payload = trimmed.startsWith("data:") ? trimmed.slice(5).trim() : trimmed;
  if (!payload || payload === "[DONE]") return { token: "" };

  const event = parseJsonObject(payload);
  if (!event) return { token: payload };

  const type = typeof event.type === "string" ? event.type : "";

  if (COPILOT_FINAL_EVENTS.includes(type)) {
    const sessionId = event.session_id ?? event.sessionId;

    return {
      token: "",
      sessionId: typeof sessionId === "number" ? sessionId : undefined,
    };
  }

  if (type === "error") {
    const detail = event.detail ?? event.message;

    throw new Error(
      typeof detail === "string" && detail
        ? detail
        : "The copilot could not answer that question."
    );
  }

  for (const key of COPILOT_TOKEN_KEYS) {
    const value = event[key];
    if (typeof value === "string") return { token: value };
  }

  return { token: "" };
}

// Streams a copilot answer, handing each text chunk to `onToken`, and resolves
// with the chat session id once the backend reports one.
export async function streamCopilotChat(
  {
    message,
    sessionId,
  }: {
    message: string;
    sessionId?: number;
  },
  onToken: (token: string) => void
): Promise<number | undefined> {
  const path = "/api/copilot/chat";
  const response = await fetch(apiUrl(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(
      sessionId === undefined ? { message } : { message, session_id: sessionId }
    ),
  });

  if (!response.ok) {
    throw await apiError(response, path);
  }

  if (!response.body) {
    const text = await response.text();
    if (text) onToken(text);

    return undefined;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let chatSessionId = sessionId;
  // The first chunk tells us whether this is JSON lines or plain text.
  let isPlainText = false;
  let buffer = "";

  const consumeLine = (line: string) => {
    const { token, sessionId: nextSessionId } = readCopilotLine(line);

    if (nextSessionId !== undefined) chatSessionId = nextSessionId;
    if (token) onToken(token);
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });

    const trimmedStart = buffer.trimStart();
    if (!trimmedStart) continue;

    if (!isPlainText) {
      // JSON lines arrive whole; anything else is a plain text stream. Short
      // prefixes wait for more data so they are not mistaken for text.
      const isJsonLines = /^(data:|\{)/.test(trimmedStart);
      if (!isJsonLines && trimmedStart.length < 5) continue;
      isPlainText = !isJsonLines;
    }

    if (isPlainText) {
      onToken(buffer);
      buffer = "";
      continue;
    }

    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    lines.forEach(consumeLine);
  }

  buffer += decoder.decode();

  if (buffer) {
    if (isPlainText) {
      onToken(buffer);
    } else {
      consumeLine(buffer);
    }
  }

  return chatSessionId;
}

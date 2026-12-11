const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type QueryParams = Record<string, string | undefined>;

async function fetchApi<T>(path: string, query: QueryParams = {}): Promise<T> {
  const url = new URL(path, API_URL);

  Object.entries(query).forEach(([key, value]) => {
    if (value) url.searchParams.set(key, value);
  });

  const response = await fetch(url.toString(), { cache: "no-store" });

  if (!response.ok) {
    throw new Error(`Request to ${path} failed with status ${response.status}`);
  }

  return (await response.json()) as T;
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

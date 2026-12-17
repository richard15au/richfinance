"use client";

import { useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { useRouter } from "next/navigation";

import { importTransactionsCsv } from "@/lib/api";
import { errorMessage } from "@/lib/utils";

type CsvImportCardProps = {
  accounts: Account[];
};

const CsvImportCard = ({ accounts }: CsvImportCardProps) => {
  const router = useRouter();
  const fileInput = useRef<HTMLInputElement>(null);
  const [accountId, setAccountId] = useState(accounts[0]?.id ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [isImported, setIsImported] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    setFile(event.target.files?.[0] ?? null);
    setError(null);
    setIsImported(false);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isUploading) return;

    if (!accountId) {
      setError("Choose the account to import into.");
      return;
    }
    if (!file) {
      setError("Choose a CSV file to import.");
      return;
    }

    setIsUploading(true);
    setError(null);
    setIsImported(false);

    try {
      await importTransactionsCsv({ file, accountId });

      setIsImported(true);
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      router.refresh();
    } catch (err) {
      setError(errorMessage(err, "The CSV could not be uploaded."));
    } finally {
      setIsUploading(false);
    }
  };

  return (
    <section className="recent-transactions">
      <h2 className="recent-transactions-label">Import transactions</h2>

      {accounts.length === 0 ? (
        <p className="text-14 rounded-xl border border-dashed border-gray-300 p-6 text-gray-500">
          No accounts yet — import a CSV once an account exists.
        </p>
      ) : (
        <form
          onSubmit={handleSubmit}
          className="flex max-w-3xl flex-col gap-4 rounded-xl border border-gray-200 p-4 sm:p-6"
        >
          <div className="flex flex-col gap-1.5">
            <label
              htmlFor="import-account"
              className="text-14 font-medium text-gray-700"
            >
              Account
            </label>
            <select
              id="import-account"
              value={accountId}
              onChange={(event) => setAccountId(event.target.value)}
              disabled={isUploading}
              className="text-14 h-10 w-full max-w-[280px] rounded-lg border border-gray-300 bg-white px-3 text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 disabled:bg-gray-25"
            >
              {accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-col gap-1.5">
            <label
              htmlFor="import-file"
              className="text-14 font-medium text-gray-700"
            >
              CSV file
            </label>
            <input
              id="import-file"
              ref={fileInput}
              type="file"
              accept=".csv,text/csv"
              onChange={handleFileChange}
              disabled={isUploading}
              aria-describedby="import-file-hint"
              className="text-14 w-full max-w-[380px] rounded-lg border border-gray-300 px-3 py-2 text-gray-900 file:mr-3 file:rounded-md file:border-0 file:bg-gray-25 file:px-3 file:py-1.5 file:font-semibold file:text-gray-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 disabled:bg-gray-25"
            />
            <p id="import-file-hint" className="text-12 text-gray-500">
              Columns: date, description, amount.
            </p>
          </div>

          {error && (
            <p
              role="alert"
              className="text-14 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-700"
            >
              {error}
            </p>
          )}

          {isImported && (
            <p
              role="status"
              className="text-14 rounded-lg border border-green-200 bg-success-25 px-4 py-3 text-success-700"
            >
              CSV accepted — the importer adds the rows in the background, so
              refresh in a moment to see them.
            </p>
          )}

          <button
            type="submit"
            disabled={isUploading}
            className="btn-primary self-start"
          >
            {isUploading ? "Uploading…" : "Import CSV"}
          </button>
        </form>
      )}
    </section>
  );
};

export default CsvImportCard;

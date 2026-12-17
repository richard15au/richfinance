"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";

import { generateMonthlyReport } from "@/lib/api";
import { errorMessage, getMonthRange } from "@/lib/utils";

const MONTH_PATTERN = /^\d{4}-(0[1-9]|1[0-2])$/;

const MonthlyReportForm = () => {
  const router = useRouter();
  const [month, setMonth] = useState(() => getMonthRange().month);
  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [generatedMonth, setGeneratedMonth] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isGenerating) return;

    if (!MONTH_PATTERN.test(month)) {
      setError("Choose a month first.");
      return;
    }

    setIsGenerating(true);
    setError(null);
    setGeneratedMonth(null);

    try {
      const report = await generateMonthlyReport(month);

      setGeneratedMonth(report.month);
      router.refresh();
    } catch (err) {
      setError(errorMessage(err, "The monthly report could not be generated."));
    } finally {
      setIsGenerating(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="flex max-w-3xl flex-col gap-4 rounded-xl border border-gray-200 p-4 sm:p-6"
    >
      <div className="flex flex-col gap-1.5">
        <label htmlFor="report-month" className="text-14 font-medium text-gray-700">
          Month
        </label>
        <input
          id="report-month"
          type="month"
          value={month}
          onChange={(event) => setMonth(event.target.value)}
          aria-describedby={error ? "report-month-error" : "report-month-hint"}
          className="text-14 h-10 w-full max-w-[220px] rounded-lg border border-gray-300 px-3 text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
        />

        {error ? (
          <p id="report-month-error" role="alert" className="text-12 text-red-600">
            {error}
          </p>
        ) : (
          <p id="report-month-hint" className="text-12 text-gray-500">
            Archives cashflow totals, category spend and anomalies for that month.
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={isGenerating} className="btn-primary">
          {isGenerating ? "Generating…" : "Generate monthly report"}
        </button>

        {generatedMonth && (
          <p role="status" className="text-12 text-success-700">
            Report for {generatedMonth} is ready below.
          </p>
        )}
      </div>
    </form>
  );
};

export default MonthlyReportForm;

"use client";

import { useCallback, useEffect, useState } from "react";

import { getAlerts, markAlertRead, scanAlerts } from "@/lib/api";
import { cn, errorMessage, formatDateTime } from "@/lib/utils";

const ALERT_TYPE_STYLES: Record<string, { label: string; className: string }> = {
  spending_spike: { label: "Spending spike", className: "border-pink-600 text-pink-700" },
  duplicate_charge: { label: "Duplicate charge", className: "border-indigo-700 text-indigo-700" },
  recurring_subscription: { label: "Recurring", className: "border-blue-600 text-blue-700" },
  budget_exceeded: { label: "Budget exceeded", className: "border-red-700 text-red-700" },
};

const DEFAULT_ALERT_TYPE = { label: "Alert", className: "border-gray-300 text-gray-700" };

const AlertsPanel = () => {
  // null means "not loaded yet"; the error state is tracked separately.
  const [alerts, setAlerts] = useState<AlertItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isScanning, setIsScanning] = useState(false);
  const [readingId, setReadingId] = useState<number | null>(null);

  const loadAlerts = useCallback(async () => {
    setError(null);
    setAlerts(null);

    try {
      setAlerts(await getAlerts());
    } catch (err) {
      setError(errorMessage(err, "Unable to load your alerts right now."));
    }
  }, []);

  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  const handleScan = async () => {
    setIsScanning(true);
    setError(null);

    try {
      setAlerts(await scanAlerts());
    } catch (err) {
      setError(errorMessage(err, "The alert scan could not be completed."));
    } finally {
      setIsScanning(false);
    }
  };

  const handleMarkRead = async (id: number) => {
    setReadingId(id);
    setError(null);

    try {
      await markAlertRead(id);
      setAlerts((current) =>
        current?.map((alert) =>
          alert.id === id ? { ...alert, is_read: true } : alert
        ) ?? current
      );
    } catch (err) {
      setError(errorMessage(err, "That alert could not be marked as read."));
    } finally {
      setReadingId(null);
    }
  };

  const isLoading = alerts === null && !error;
  const alertList = alerts ?? [];

  return (
    <section className="recent-transactions">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h2 className="recent-transactions-label">Alerts</h2>

        <button
          type="button"
          onClick={handleScan}
          disabled={isScanning}
          className="text-14 rounded-lg border border-bankGradient px-4 py-2.5 font-semibold text-bankGradient transition-colors hover:bg-blue-25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isScanning ? "Scanning…" : "Scan now"}
        </button>
      </header>

      {error && (
        <div className="text-14 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-700">
          <p role="alert">{error}</p>
          <button
            type="button"
            onClick={loadAlerts}
            className="font-semibold underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
          >
            Retry
          </button>
        </div>
      )}

      {isLoading && (
        <div role="status" className="flex flex-col gap-3">
          <span className="sr-only">Loading alerts…</span>
          {[0, 1, 2].map((placeholder) => (
            <div
              key={placeholder}
              className="h-[74px] animate-pulse rounded-xl border border-gray-200 bg-gray-25"
            />
          ))}
        </div>
      )}

      {alerts !== null && alertList.length === 0 && (
        <p className="text-14 rounded-xl border border-dashed border-gray-300 p-6 text-gray-500">
          No alerts yet — use Scan now to check this month for spending spikes,
          duplicate charges and renewals.
        </p>
      )}

      {alertList.length > 0 && (
        <ul className="flex flex-col gap-3">
          {alertList.map((alert) => {
            const badge =
              ALERT_TYPE_STYLES[alert.alert_type] ?? DEFAULT_ALERT_TYPE;

            return (
              <li
                key={alert.id}
                className={cn(
                  "flex flex-col gap-2 rounded-xl border p-4",
                  alert.is_read ? "border-gray-200" : "border-blue-100 bg-blue-25"
                )}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={cn("category-badge text-12 font-medium", badge.className)}
                    >
                      {badge.label}
                    </span>
                    <h3 className="text-14 font-semibold text-gray-900">
                      {alert.title}
                    </h3>
                  </div>

                  {!alert.is_read && (
                    <button
                      type="button"
                      onClick={() => handleMarkRead(alert.id)}
                      disabled={readingId === alert.id}
                      className="text-12 font-semibold text-bankGradient underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {readingId === alert.id ? "Marking…" : "Mark read"}
                    </button>
                  )}
                </div>

                <p className="text-14 text-gray-600">{alert.details}</p>

                <p className="text-12 text-gray-500">
                  {formatDateTime(new Date(alert.created_at)).dateTime}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
};

export default AlertsPanel;

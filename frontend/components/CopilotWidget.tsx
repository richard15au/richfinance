"use client";

import { useState, type FormEvent } from "react";
import { MessageSquare, X } from "lucide-react";

import { COPILOT_GUARDRAIL, streamCopilotChat } from "@/lib/api";
import { cn, errorMessage } from "@/lib/utils";

const STARTER_PROMPTS = [
  "Compare my dining spend this month vs last month",
  "List my recurring subscriptions",
  "Where can I save $300/month?",
];

type CopilotMessage = {
  role: "user" | "assistant";
  content: string;
};

const CopilotWidget = () => {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<CopilotMessage[]>([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<number>();

  const ask = async (question: string) => {
    const message = question.trim();
    if (!message || isStreaming) return;

    setError(null);
    setInput("");
    setMessages((current) => [
      ...current,
      { role: "user", content: message },
      { role: "assistant", content: "" },
    ]);
    setIsStreaming(true);

    try {
      const nextSessionId = await streamCopilotChat(
        { message, sessionId },
        (token) => {
          setMessages((current) => {
            const updated = [...current];
            const last = updated[updated.length - 1];

            updated[updated.length - 1] = {
              ...last,
              content: last.content + token,
            };

            return updated;
          });
        }
      );

      if (nextSessionId !== undefined) setSessionId(nextSessionId);
    } catch (err) {
      setError(errorMessage(err, "The copilot could not answer that question."));
      // Drop the empty answer bubble so the panel does not show a blank message.
      setMessages((current) => {
        const last = current[current.length - 1];

        return last?.role === "assistant" && !last.content
          ? current.slice(0, -1)
          : current;
      });
    } finally {
      setIsStreaming(false);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void ask(input);
  };

  return (
    <div className="fixed bottom-6 right-6 z-50 flex flex-col items-end gap-3">
      {isOpen && (
        <section
          aria-label="RichFinance Copilot"
          className="flex w-[min(92vw,380px)] flex-col rounded-2xl border border-gray-200 bg-white shadow-chart"
        >
          <header className="flex items-center justify-between gap-2 border-b border-gray-200 px-4 py-3">
            <div>
              <h2 className="text-16 font-semibold text-gray-900">
                RichFinance Copilot
              </h2>
              <p className="text-12 text-gray-500">Answers from your own data</p>
            </div>

            <button
              type="button"
              onClick={() => setIsOpen(false)}
              aria-label="Close RichFinance Copilot"
              className="rounded-lg p-1.5 text-gray-500 transition-colors hover:bg-gray-25 hover:text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
            >
              <X className="size-5" aria-hidden="true" />
            </button>
          </header>

          <div
            aria-live="polite"
            className="custom-scrollbar flex max-h-[320px] flex-col gap-3 overflow-y-auto px-4 py-4"
          >
            {messages.length === 0 ? (
              <>
                <p className="text-14 text-gray-600">
                  Ask about your spending, budgets or subscriptions.
                </p>

                <ul className="flex flex-col gap-2">
                  {STARTER_PROMPTS.map((prompt) => (
                    <li key={prompt}>
                      <button
                        type="button"
                        onClick={() => ask(prompt)}
                        disabled={isStreaming}
                        className="text-14 w-full rounded-lg border border-gray-200 px-3 py-2 text-left text-gray-700 transition-colors hover:bg-gray-25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {prompt}
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <ul className="flex flex-col gap-3">
                {messages.map((message, index) => (
                  <li
                    key={index}
                    className={cn(
                      "text-14 max-w-[85%] whitespace-pre-wrap rounded-xl px-3 py-2",
                      message.role === "user"
                        ? "self-end bg-blue-600 text-white"
                        : "self-start border border-gray-200 bg-gray-25 text-gray-900"
                    )}
                  >
                    {message.content ||
                      (isStreaming ? "Thinking…" : "")}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {error && (
            <p
              role="alert"
              className="text-12 mx-4 mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-red-700"
            >
              {error}
            </p>
          )}

          <form
            onSubmit={handleSubmit}
            className="flex items-center gap-2 border-t border-gray-200 px-4 py-3"
          >
            <label htmlFor="copilot-question" className="sr-only">
              Message the RichFinance Copilot
            </label>
            <input
              id="copilot-question"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="Ask about your spending"
              disabled={isStreaming}
              className="text-14 h-10 w-full rounded-lg border border-gray-300 px-3 text-gray-900 placeholder:text-gray-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 disabled:bg-gray-25"
            />
            <button
              type="submit"
              disabled={isStreaming || !input.trim()}
              className="btn-primary shrink-0"
            >
              {isStreaming ? "Sending…" : "Send"}
            </button>
          </form>

          <p className="text-12 border-t border-gray-200 px-4 py-3 text-gray-500">
            {COPILOT_GUARDRAIL}
          </p>
        </section>
      )}

      <button
        type="button"
        onClick={() => setIsOpen((open) => !open)}
        aria-expanded={isOpen}
        aria-label={isOpen ? "Close RichFinance Copilot" : "Open RichFinance Copilot"}
        className="flex size-14 items-center justify-center rounded-full bg-bankGradient text-white shadow-chart transition-colors hover:bg-blue-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
      >
        {isOpen ? (
          <X className="size-6" aria-hidden="true" />
        ) : (
          <MessageSquare className="size-6" aria-hidden="true" />
        )}
      </button>
    </div>
  );
};

export default CopilotWidget;

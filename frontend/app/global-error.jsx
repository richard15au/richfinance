"use client";

export default function GlobalError({ error, reset }) {
  return (
    <html lang="en">
      <body>
        <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-8 text-center">
          <h1 className="text-24 font-semibold text-gray-900">
            Something went wrong
          </h1>
          <p className="text-14 max-w-md text-gray-600">
            {error?.message ?? "An unexpected error occurred."}
          </p>
          <button
            type="button"
            onClick={() => reset()}
            className="text-14 rounded-lg bg-blue-600 px-4 py-2.5 font-semibold text-white"
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}

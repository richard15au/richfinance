import { NextResponse } from "next/server";

// Sentry has been removed from RichFinance. This route only exists so the old
// path keeps answering, and it can be deleted along with the directory.
export async function GET() {
  return NextResponse.json({ error: "Not found" }, { status: 404 });
}

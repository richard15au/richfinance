import Link from "next/link";

import { cn } from "@/lib/utils";

export const BankTabItem = ({ account, activeAccountId }: BankTabItemProps) => {
  const isActive = activeAccountId === account.id;

  return (
    <Link
      href={`/transaction-history?id=${account.id}`}
      className={cn(`banktab-item`, {
        " border-blue-600": isActive,
      })}
    >
      <p
        className={cn(`text-16 line-clamp-1 flex-1 font-medium text-gray-500`, {
          " text-blue-600": isActive,
        })}
      >
        {account.name}
      </p>
    </Link>
  );
};

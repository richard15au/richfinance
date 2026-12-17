/* eslint-disable no-unused-vars */

declare type SearchParamProps = {
  params: { [key: string]: string };
  searchParams: { [key: string]: string | string[] | undefined };
};

// ========================================
// API resources
// ========================================

declare type Account = {
  id: string;
  name: string;
  account_type: string;
  currency: string;
  balance: number;
};

declare type Transaction = {
  id: string;
  account_id: string;
  date: string;
  merchant: string;
  category: string;
  amount: number;
  tx_type: string;
  is_recurring: boolean;
};

declare type CategoryTotal = {
  category: string;
  total: number;
};

declare type Budget = {
  category: string;
  monthly_limit: number;
  month: string;
};

declare type AlertItem = {
  id: number;
  alert_type: string;
  title: string;
  details: string;
  is_read: boolean;
  created_at: string;
};

declare type ArchivedReport = {
  id: number;
  month: string;
  created_at: string;
};

declare type ImportAccepted = {
  s3_key: string;
};

// The fixed demo user that renders the app (no authentication needed).
declare type User = {
  firstName: string;
  lastName: string;
  name: string;
  email: string;
};

// ========================================
// Components
// ========================================

declare interface CreditCardProps {
  account: Account;
  userName: string;
}

declare interface HeaderBoxProps {
  type?: "title" | "greeting";
  title: string;
  subtext: string;
  user?: string;
}

declare interface MobileNavProps {
  user: User;
}

declare interface SiderbarProps {
  user: User;
}

declare interface FooterProps {
  user: User;
  type?: "mobile" | "desktop";
}

declare interface TotalBalanceBoxProps {
  accounts: Account[];
  totalBanks: number;
  totalCurrentBalance: number;
}

declare interface DoughnutChartProps {
  labels: string[];
  values: number[];
}

declare interface BudgetListProps {
  budgets: Budget[];
  spending: CategoryTotal[];
}

declare interface RecentTransactionsProps {
  transactions: Transaction[];
}

declare interface RightSidebarProps {
  user: User;
  accounts: Account[];
  spending: CategoryTotal[];
}

declare interface BankTabItemProps {
  account: Account;
  activeAccountId?: string;
}

declare interface TransactionTableProps {
  transactions: Transaction[];
}

declare interface CategoryBadgeProps {
  category: string;
}

declare interface PaginationProps {
  page: number;
  totalPages: number;
}

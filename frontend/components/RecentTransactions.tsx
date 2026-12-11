import Link from 'next/link'
import TransactionsTable from './TransactionsTable'
import { sortTransactionsByDate } from '@/lib/utils'

const RECENT_TRANSACTIONS_LIMIT = 5;

const RecentTransactions = ({ transactions }: RecentTransactionsProps) => {
  const recentTransactions = sortTransactionsByDate(transactions).slice(
    0,
    RECENT_TRANSACTIONS_LIMIT
  );

  return (
    <section className="recent-transactions">
      <header className="flex items-center justify-between">
        <h2 className="recent-transactions-label">Recent transactions</h2>
        <Link href="/transaction-history" className="view-all-btn">
          View all
        </Link>
      </header>

      <TransactionsTable transactions={recentTransactions} />
    </section>
  )
}

export default RecentTransactions

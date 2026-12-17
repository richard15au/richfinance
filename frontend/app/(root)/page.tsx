import AlertsPanel from '@/components/AlertsPanel'
import BankCard from '@/components/BankCard'
import BudgetList from '@/components/BudgetList'
import DoughnutChart from '@/components/DoughnutChart'
import HeaderBox from '@/components/HeaderBox'
import RecentTransactions from '@/components/RecentTransactions'
import RightSidebar from '@/components/RightSidebar'
import TotalBalanceBox from '@/components/TotalBalanceBox'
import { DEMO_USER } from '@/constants'
import {
  getAccounts,
  getBudgets,
  getSpendingByCategory,
  getTransactions,
} from '@/lib/api'
import { getMonthRange } from '@/lib/utils'

const Home = async () => {
  // Spending and budgets are always scoped to the current month.
  const { start, end, month } = getMonthRange();

  let accounts: Account[] = [];
  let transactions: Transaction[] = [];
  let spending: CategoryTotal[] = [];
  let budgets: Budget[] = [];
  let apiError = false;

  try {
    const [accountsData, transactionsData, spendingData, budgetsData] =
      await Promise.all([
        getAccounts(),
        getTransactions(),
        getSpendingByCategory({ start, end }),
        getBudgets(month),
      ]);

    accounts = accountsData;
    transactions = transactionsData;
    spending = spendingData;
    budgets = budgetsData;
  } catch (error) {
    apiError = true;
    console.error('Failed to load the RichFinance dashboard:', error);
  }

  const totalCurrentBalance = accounts.reduce(
    (total, account) => total + account.balance,
    0
  );

  return (
    <section className="home">
      <div className="home-content">
        <header className="home-header">
          <HeaderBox
            type="greeting"
            title="Welcome"
            user={DEMO_USER.firstName}
            subtext="Access and manage your accounts and transactions efficiently."
          />

          <TotalBalanceBox
            accounts={accounts}
            totalBanks={accounts.length}
            totalCurrentBalance={totalCurrentBalance}
          />
        </header>

        {apiError && (
          <p className="text-14 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-700">
            Unable to reach the RichFinance API. Check that the backend is
            running and that NEXT_PUBLIC_API_URL points to it.
          </p>
        )}

        <section className="flex w-full flex-col gap-4">
          <h2 className="recent-transactions-label">Your accounts</h2>

          {accounts.length > 0 ? (
            <div className="flex flex-wrap gap-6">
              {accounts.map((account) => (
                <BankCard
                  key={account.id}
                  account={account}
                  userName={DEMO_USER.name}
                />
              ))}
            </div>
          ) : (
            <p className="text-14 text-gray-500">No accounts available yet.</p>
          )}
        </section>

        <AlertsPanel />

        <section className="recent-transactions">
          <h2 className="recent-transactions-label">Spending by category</h2>

          {spending.length > 0 ? (
            <div className="max-w-[320px]">
              <DoughnutChart
                labels={spending.map((item) => item.category)}
                values={spending.map((item) => item.total)}
              />
            </div>
          ) : (
            <p className="text-14 text-gray-500">
              No spending recorded this month.
            </p>
          )}
        </section>

        <BudgetList budgets={budgets} spending={spending} />

        <RecentTransactions transactions={transactions} />
      </div>

      <RightSidebar
        user={DEMO_USER}
        accounts={accounts}
        spending={spending}
      />
    </section>
  )
}

export default Home

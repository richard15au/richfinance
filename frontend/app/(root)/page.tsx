import AccountBalanceCard from '@/components/AccountBalanceCard'
import AlertsPanel from '@/components/AlertsPanel'
import BudgetList from '@/components/BudgetList'
import CsvImportCard from '@/components/CsvImportCard'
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
import { formatAmount, formatDateTime, getMonthRange } from '@/lib/utils'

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

  const monthlySpend = spending.reduce((total, item) => total + item.total, 0);
  const monthlyBudget = budgets.reduce(
    (total, budget) => total + budget.monthly_limit,
    0
  );

  // One row per recurring merchant, keeping the most recent charge for each.
  const recurringByMerchant = new Map<string, Transaction>();

  transactions
    .filter((transaction) => transaction.is_recurring)
    .forEach((transaction) => {
      const latest = recurringByMerchant.get(transaction.merchant);

      if (
        !latest ||
        new Date(transaction.date).getTime() > new Date(latest.date).getTime()
      ) {
        recurringByMerchant.set(transaction.merchant, transaction);
      }
    });

  const recurringBills = Array.from(recurringByMerchant.values()).sort(
    (a, b) => new Date(b.date).getTime() - new Date(a.date).getTime()
  );

  const summaryStats = [
    { label: 'Monthly Spend', value: formatAmount(monthlySpend) },
    { label: 'Monthly Budget', value: formatAmount(monthlyBudget) },
    { label: 'Recurring Bills', value: String(recurringBills.length) },
  ];

  return (
    <section className="home">
      <div className="home-content">
        <header className="home-header">
          <HeaderBox
            type="greeting"
            title="Welcome"
            user={DEMO_USER.firstName}
            subtext="Track your balances, monthly budgets, spending, and local AI insights."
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

        <dl className="grid w-full grid-cols-1 gap-4 rounded-xl border border-gray-200 p-4 sm:grid-cols-3 sm:p-6">
          {summaryStats.map((stat) => (
            <div key={stat.label} className="flex flex-col gap-1">
              <dt className="text-12 font-medium text-gray-600">
                {stat.label}
              </dt>
              <dd className="text-20 font-semibold text-gray-900">
                {stat.value}
              </dd>
            </div>
          ))}
        </dl>

        <section className="flex w-full flex-col gap-4">
          <h2 className="recent-transactions-label">Accounts & Balances</h2>

          {accounts.length > 0 ? (
            <div className="flex flex-wrap gap-6">
              {accounts.map((account) => (
                <AccountBalanceCard key={account.id} account={account} />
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

        <section className="recent-transactions">
          <h2 className="recent-transactions-label">
            Recurring Subscriptions
          </h2>

          {recurringBills.length > 0 ? (
            <ul className="flex flex-col gap-3">
              {recurringBills.map((transaction) => (
                <li
                  key={transaction.id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-gray-200 px-4 py-3"
                >
                  <div className="flex flex-col">
                    <p className="text-14 font-medium text-gray-900">
                      {transaction.merchant}
                    </p>
                    <p className="text-12 text-gray-500">
                      {formatDateTime(new Date(transaction.date)).dateOnly}
                    </p>
                  </div>

                  <p className="text-14 shrink-0 font-semibold text-gray-900">
                    {formatAmount(transaction.amount)}
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-14 text-gray-500">
              No recurring bills detected yet.
            </p>
          )}
        </section>

        <CsvImportCard accounts={accounts} />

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

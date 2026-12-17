import { BankTabItem } from '@/components/BankTabItem'
import CsvImportCard from '@/components/CsvImportCard'
import HeaderBox from '@/components/HeaderBox'
import { Pagination } from '@/components/Pagination'
import TransactionsTable from '@/components/TransactionsTable'
import { getAccounts, getTransactions } from '@/lib/api'
import { formatAmount } from '@/lib/utils'

const ROWS_PER_PAGE = 10;

const TransactionHistory = async ({ searchParams: { id, page } }: SearchParamProps) => {
  let accounts: Account[] = [];
  let transactions: Transaction[] = [];
  let apiError = false;
  let activeAccountId = id as string | undefined;

  try {
    accounts = await getAccounts();
    activeAccountId = activeAccountId || accounts[0]?.id;

    if (activeAccountId) {
      transactions = await getTransactions({ accountId: activeAccountId });
    }
  } catch (error) {
    apiError = true;
    console.error('Failed to load the transaction history:', error);
  }

  const activeAccount = accounts.find((account) => account.id === activeAccountId);

  const totalPages = Math.max(1, Math.ceil(transactions.length / ROWS_PER_PAGE));
  const requestedPage = Number(page as string) || 1;
  const currentPage = Math.min(Math.max(requestedPage, 1), totalPages);

  const indexOfLastTransaction = currentPage * ROWS_PER_PAGE;
  const indexOfFirstTransaction = indexOfLastTransaction - ROWS_PER_PAGE;

  const currentTransactions = transactions.slice(
    indexOfFirstTransaction, indexOfLastTransaction
  );

  return (
    <div className="transactions">
      <div className="transactions-header">
        <HeaderBox
          title="Transaction History"
          subtext="See your account details and transactions."
        />
      </div>

      <div className="space-y-6">
        {accounts.length > 1 && (
          <div className="flex w-full flex-nowrap overflow-x-auto">
            {accounts.map((account) => (
              <BankTabItem
                key={account.id}
                account={account}
                activeAccountId={activeAccountId}
              />
            ))}
          </div>
        )}

        {activeAccount && (
          <div className="transactions-account">
            <div className="flex flex-col gap-2">
              <h2 className="text-18 font-bold text-white">{activeAccount.name}</h2>
              <p className="text-14 capitalize text-blue-25">
                {activeAccount.account_type}
              </p>
              <p className="text-14 font-semibold tracking-[1.1px] text-white">
                ●●●● ●●●● ●●●● {activeAccount.id.slice(-4).toUpperCase()}
              </p>
            </div>

            <div className='transactions-account-balance'>
              <p className="text-14">Current balance</p>
              <p className="text-24 text-center font-bold">
                {formatAmount(activeAccount.balance, activeAccount.currency)}
              </p>
            </div>
          </div>
        )}

        {apiError && (
          <p className="text-14 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-700">
            Unable to reach the RichFinance API. Check that the backend is
            running and that NEXT_PUBLIC_API_URL points to it.
          </p>
        )}

        <section className="flex w-full flex-col gap-6">
          <TransactionsTable transactions={currentTransactions} />

          {totalPages > 1 && (
            <div className="my-4 w-full">
              <Pagination totalPages={totalPages} page={currentPage} />
            </div>
          )}
        </section>

        <CsvImportCard accounts={accounts} />
      </div>
    </div>
  )
}

export default TransactionHistory

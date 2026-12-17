import AccountBalanceCard from '@/components/AccountBalanceCard'
import HeaderBox from '@/components/HeaderBox'
import { getAccounts } from '@/lib/api'

const MyBanks = async () => {
  let accounts: Account[] = [];
  let apiError = false;

  try {
    accounts = await getAccounts();
  } catch (error) {
    apiError = true;
    console.error('Failed to load the accounts:', error);
  }

  return (
    <section className='flex'>
      <div className="my-banks">
        <HeaderBox
          title="Tracked Accounts"
          subtext="Local checking, savings, and credit accounts tracked in RichFinance."
        />

        {apiError && (
          <p className="text-14 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-700">
            Unable to reach the RichFinance API. Check that the backend is
            running and that NEXT_PUBLIC_API_URL points to it.
          </p>
        )}

        <div className="space-y-4">
          <h2 className="header-2">Balances</h2>

          {accounts.length > 0 ? (
            <div className="flex flex-wrap gap-6">
              {accounts.map((account) => (
                <AccountBalanceCard key={account.id} account={account} />
              ))}
            </div>
          ) : (
            <p className="text-14 text-gray-500">No accounts available yet.</p>
          )}
        </div>
      </div>
    </section>
  )
}

export default MyBanks

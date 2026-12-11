import BankCard from '@/components/BankCard'
import HeaderBox from '@/components/HeaderBox'
import { DEMO_USER } from '@/constants'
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
          title="My Accounts"
          subtext="Every account RichFinance tracks for you."
        />

        {apiError && (
          <p className="text-14 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-700">
            Unable to reach the RichFinance API. Check that the backend is
            running and that NEXT_PUBLIC_API_URL points to it.
          </p>
        )}

        <div className="space-y-4">
          <h2 className="header-2">Your cards</h2>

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
        </div>
      </div>
    </section>
  )
}

export default MyBanks

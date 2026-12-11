import Link from 'next/link'
import BankCard from './BankCard'
import { formatAmount } from '@/lib/utils'

const TOP_CATEGORIES_LIMIT = 5;

const RightSidebar = ({ user, accounts, spending }: RightSidebarProps) => {
  const topCategories = [...spending]
    .sort((a, b) => b.total - a.total)
    .slice(0, TOP_CATEGORIES_LIMIT);

  return (
    <aside className="right-sidebar">
      <section className="flex flex-col pb-8">
        <div className="profile-banner" />
        <div className="profile">
          <div className="profile-img">
            <span className="text-5xl font-bold text-blue-500">{user.firstName[0]}</span>
          </div>

          <div className="profile-details">
            <h1 className='profile-name'>{user.name}</h1>
            <p className="profile-email">{user.email}</p>
          </div>
        </div>
      </section>

      <section className="banks">
        <div className="flex w-full justify-between">
          <h2 className="header-2">My Accounts</h2>
          <Link href="/my-banks" className="view-all-btn">
            View all
          </Link>
        </div>

        {accounts.length > 0 ? (
          <div className="relative flex flex-1 flex-col items-center justify-center gap-5">
            <div className='relative z-10'>
              <BankCard
                account={accounts[0]}
                userName={user.name}
              />
            </div>
            {accounts[1] && (
              <div className="absolute right-0 top-8 z-0 w-[90%]">
                <BankCard
                  account={accounts[1]}
                  userName={user.name}
                />
              </div>
            )}
          </div>
        ) : (
          <p className="text-14 text-gray-500">No accounts available yet.</p>
        )}

        <div className="mt-10 flex flex-1 flex-col gap-6">
          <h2 className="header-2">Top spending this month</h2>

          {topCategories.length > 0 ? (
            <div className='space-y-5'>
              {topCategories.map((category) => (
                <div
                  key={category.category}
                  className="text-14 flex items-center justify-between gap-2"
                >
                  <p className="font-medium text-gray-700">{category.category}</p>
                  <p className="font-semibold text-gray-900">{formatAmount(category.total)}</p>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-14 text-gray-500">No spending recorded this month.</p>
          )}
        </div>
      </section>
    </aside>
  )
}

export default RightSidebar

import Link from 'next/link'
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
          <ul className="flex flex-col gap-3">
            {accounts.map((account) => (
              <li key={account.id}>
                <Link
                  href="/my-banks"
                  className="text-14 flex items-center justify-between gap-3 rounded-xl border border-gray-200 px-4 py-3 transition-colors hover:bg-gray-25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                >
                  <span className="flex min-w-0 flex-col items-start gap-1">
                    <span className="truncate font-medium text-gray-900">
                      {account.name}
                    </span>
                    <span className="category-badge text-12 border-gray-300 font-medium capitalize text-gray-700">
                      {account.account_type}
                    </span>
                  </span>

                  <span className="shrink-0 font-semibold text-gray-900">
                    {formatAmount(account.balance, account.currency)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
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

        <p className="text-12 text-gray-500">100% Local · Synthetic Data</p>
      </section>
    </aside>
  )
}

export default RightSidebar

import { formatAmount } from '@/lib/utils'

type AccountBalanceCardProps = {
  account: Account;
};

const AccountBalanceCard = ({ account }: AccountBalanceCardProps) => {
  return (
    <article className="flex w-full max-w-[320px] flex-col gap-4 rounded-xl border border-gray-200 bg-white p-5 shadow-chart">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-16 font-semibold text-gray-900">{account.name}</h3>

        <span className="category-badge text-12 shrink-0 border-gray-300 font-medium capitalize text-gray-700">
          {account.account_type}
        </span>
      </div>

      <div className="flex flex-col gap-1">
        <p className="text-12 text-gray-500">{account.currency}</p>
        <p className="text-20 font-semibold text-gray-900">
          {formatAmount(account.balance, account.currency)}
        </p>
      </div>
    </article>
  )
}

export default AccountBalanceCard

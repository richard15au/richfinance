import { formatAmount } from '@/lib/utils'
import Image from 'next/image'
import Link from 'next/link'

const BankCard = ({ account, userName }: CreditCardProps) => {
  return (
    <Link href={`/transaction-history?id=${account.id}`} className="bank-card">
      <div className="bank-card_content">
        <div>
          <h1 className="text-16 font-semibold text-white">{account.name}</h1>
          <p className="font-ibm-plex-serif font-black text-white">
            {formatAmount(account.balance, account.currency)}
          </p>
        </div>

        <article className="flex flex-col gap-2">
          <div className="flex justify-between">
            <h1 className="text-12 font-semibold text-white">{userName}</h1>
            <h2 className="text-12 font-semibold capitalize text-white">
              {account.account_type}
            </h2>
          </div>
          <p className="text-14 font-semibold tracking-[1.1px] text-white">
            ●●●● ●●●● ●●●●{' '}
            <span className="text-16">{account.id.slice(-4).toUpperCase()}</span>
          </p>
        </article>
      </div>

      <div className="bank-card_icon">
        <Image
          src="/icons/Paypass.svg"
          width={20}
          height={24}
          alt="pay"
        />
        <Image
          src="/icons/mastercard.svg"
          width={45}
          height={32}
          alt="mastercard"
          className="ml-5"
        />
      </div>

      <Image
        src="/icons/lines.png"
        width={316}
        height={190}
        alt="lines"
        className="absolute top-0 left-0"
      />
    </Link>
  )
}

export default BankCard

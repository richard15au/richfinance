import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { transactionCategoryStyles } from "@/constants"
import { cn, formatAmount, formatDateTime } from "@/lib/utils"

const CategoryBadge = ({ category }: CategoryBadgeProps) => {
  const {
    borderColor,
    backgroundColor,
    textColor,
    chipBackgroundColor,
   } = transactionCategoryStyles[category as keyof typeof transactionCategoryStyles] || transactionCategoryStyles.default

  return (
    <div className={cn('category-badge', borderColor, chipBackgroundColor)}>
      <div className={cn('size-2 rounded-full', backgroundColor)} />
      <p className={cn('text-[12px] font-medium', textColor)}>{category}</p>
    </div>
  )
}

const TransactionsTable = ({ transactions }: TransactionTableProps) => {
  if (transactions.length === 0) {
    return (
      <div className="flex-center text-14 w-full rounded-xl border border-dashed border-gray-300 p-6 text-gray-500">
        No transactions to show yet.
      </div>
    )
  }

  return (
    <Table>
      <TableHeader className="bg-[#f9fafb]">
        <TableRow>
          <TableHead className="px-2">Transaction</TableHead>
          <TableHead className="px-2">Amount</TableHead>
          <TableHead className="px-2">Date</TableHead>
          <TableHead className="px-2 max-md:hidden">Type</TableHead>
          <TableHead className="px-2 max-md:hidden">Category</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {transactions.map((transaction: Transaction) => {
          // Money leaving the account is negative, money coming in is positive.
          const isDebit = transaction.amount < 0;

          return (
            <TableRow
              key={transaction.id}
              className={isDebit ? 'bg-[#FFFBFA]' : 'bg-[#F6FEF9]'}
            >
              <TableCell className="max-w-[250px] pl-2 pr-10">
                <h1 className="text-14 truncate font-semibold text-[#344054]">
                  {transaction.merchant}
                </h1>
              </TableCell>

              <TableCell className={`pl-2 pr-10 font-semibold ${
                isDebit ? 'text-[#f04438]' : 'text-[#039855]'
              }`}>
                {formatAmount(transaction.amount)}
              </TableCell>

              <TableCell className="min-w-32 pl-2 pr-10">
                {formatDateTime(new Date(transaction.date)).dateTime}
              </TableCell>

              <TableCell className="pl-2 pr-10 capitalize min-w-24">
                {transaction.tx_type}
                {transaction.is_recurring && (
                  <span className="text-12 ml-1 normal-case text-gray-500">
                    &middot; recurring
                  </span>
                )}
              </TableCell>

              <TableCell className="pl-2 pr-10 max-md:hidden">
                <CategoryBadge category={transaction.category} />
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

export default TransactionsTable

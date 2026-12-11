import { Progress } from "@/components/ui/progress";
import { cn, formatAmount } from "@/lib/utils";

const BudgetList = ({ budgets, spending }: BudgetListProps) => {
  return (
    <section className="recent-transactions">
      <h2 className="recent-transactions-label">Budgets</h2>

      {budgets.length === 0 ? (
        <p className="text-14 text-gray-500">
          No budgets have been set for this month.
        </p>
      ) : (
        <div className="flex flex-col gap-4">
          {budgets.map((budget) => {
            const spent =
              spending.find((item) => item.category === budget.category)?.total ?? 0;
            const limit = budget.monthly_limit;
            const isOverBudget = limit > 0 && spent > limit;
            const percentage =
              limit > 0 ? Math.min(100, Math.round((spent / limit) * 100)) : 0;

            return (
              <div
                key={`${budget.category}-${budget.month}`}
                className="flex flex-col gap-2 rounded-xl border border-gray-200 p-4"
              >
                <div className="text-14 flex items-center justify-between gap-2 font-medium">
                  <h3 className="text-gray-900">{budget.category}</h3>
                  <p className={isOverBudget ? "text-red-600" : "text-gray-600"}>
                    {formatAmount(spent)} / {formatAmount(limit)}
                  </p>
                </div>

                <Progress
                  value={percentage}
                  className="h-2 w-full bg-gray-100"
                  indicatorClassName={cn(
                    "h-2 w-full",
                    isOverBudget ? "bg-red-500" : "bg-green-500"
                  )}
                />
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
};

export default BudgetList;

import HeaderBox from '@/components/HeaderBox'
import MonthlyReportForm from '@/components/MonthlyReportForm'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { getReportDownloadUrl, getReports } from '@/lib/api'
import { formatDateTime } from '@/lib/utils'

const Reports = async () => {
  let reports: ArchivedReport[] = [];
  let apiError = false;

  try {
    reports = await getReports();
  } catch (error) {
    apiError = true;
    console.error('Failed to load the reports:', error);
  }

  return (
    <div className="transactions">
      <div className="transactions-header">
        <HeaderBox
          title="Reports"
          subtext="Generate a monthly summary and download the archived copies."
        />
      </div>

      <div className="flex w-full flex-col gap-8">
        <MonthlyReportForm />

        <section className="flex w-full max-w-3xl flex-col gap-4">
          <h2 className="header-2">Archived reports</h2>

          {apiError ? (
            <p className="text-14 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-700">
              Unable to reach the RichFinance API. Check that the backend is
              running and that NEXT_PUBLIC_API_URL points to it.
            </p>
          ) : reports.length === 0 ? (
            <p className="text-14 rounded-xl border border-dashed border-gray-300 p-6 text-gray-500">
              No reports yet — generate one above for any month you want to keep.
            </p>
          ) : (
            <Table>
              <TableHeader className="bg-[#f9fafb]">
                <TableRow>
                  <TableHead scope="col" className="px-4">
                    Month
                  </TableHead>
                  <TableHead scope="col" className="px-4">
                    Generated
                  </TableHead>
                  <TableHead scope="col" className="px-4 text-right">
                    File
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {reports.map((report) => (
                  <TableRow key={report.id}>
                    <TableCell className="text-14 px-4 font-semibold text-gray-700">
                      {report.month}
                    </TableCell>
                    <TableCell className="text-14 px-4 text-gray-600">
                      {formatDateTime(new Date(report.created_at)).dateTime}
                    </TableCell>
                    <TableCell className="text-14 px-4 text-right">
                      <a
                        href={getReportDownloadUrl(report.id)}
                        className="font-semibold text-bankGradient underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
                      >
                        Download
                      </a>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </section>
      </div>
    </div>
  )
}

export default Reports

import React, { useState } from 'react'
import { FileDown, FileSpreadsheet } from 'lucide-react'
import { exportReportToPdf } from '../../lib/pdf.js'
import { exportReportToExcel } from '../../lib/excel.js'
import { guardExport } from '../../lib/exportGuard.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { toast } from './Dialog.jsx'
import { getErrorMessage } from '../../api/client.js'
import { T, tr } from '../../i18n/LanguageContext.jsx'

// Export the rows currently listed in a register (already filtered on screen) as a real downloaded
// PDF / Excel file — the accountant's hand-off need. A pop-up first says what is being taken (period,
// filters, record count; a warning for "all dates" or a cut-short list), the file's heading repeats it
// with who took it, and the Audit Trail records it (client, 2026-11-26).
//   screen   — the list's name for the pop-up / audit (defaults to the title)
//   start/end — the date range on screen ('' = all dates); filters — [[label, value], …]
//   available — how many records match on the server, when `rows` may hold fewer
//   summary  — optional { title, columns, rows }: a small table put above the rows in the file (2026-12-10)
//   label    — optional text shown before the two buttons (e.g. "Download")
//   loadRows — optional async () => rows, fetched only when a button is clicked (a server-paged list such as
//              the Audit Trail, QA 2026-12-13 1-22); the buttons then show whenever `available` > 0
const todayIST = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

export default function ExportButtons({ title, columns, rows, total, screen, start, end, filters, available, noDates, summary, label, loadRows }) {
  const { user } = useAuth() || {}
  const [busy, setBusy] = useState(false)
  if (loadRows ? !available : !rows?.length) return null
  const run = async (format, fn) => {
    let list = rows
    if (loadRows) {
      setBusy(true)
      try { list = await loadRows() } catch (ex) { toast(getErrorMessage(ex), 'error'); return } finally { setBusy(false) }
      if (!list?.length) return
    }
    const heading = await guardExport({ screen: screen || title, format, start, end, filters, count: list.length, available, noDates, user })
    if (heading == null) return
    // the file name carries the period, like Reports: Donation_Register_2026-12-01_to_2026-12-13 (QA 2026-12-13, 7-28)
    const range = !noDates && start ? { start, end: end || todayIST() } : undefined
    fn({ title, subtitle: heading, columns, rows: list, total, ...(range ? { range } : {}), ...(summary ? { summary } : {}) })
  }
  return (
    <span className="inline-flex items-center gap-1.5">
      {label && <span className="text-[0.8125rem] font-semibold text-gray-600 mr-0.5">{label}</span>}
      <button type="button" disabled={busy} onClick={() => run('PDF', exportReportToPdf)} className="btn-outline !py-2 text-[0.75rem]" title={tr("Download PDF")}><FileDown size={14} />{' '}<T>PDF</T></button>
      <button type="button" disabled={busy} onClick={() => run('Excel', exportReportToExcel)} className="btn-outline !py-2 text-[0.75rem]" title={tr("Download Excel")}><FileSpreadsheet size={14} />{' '}<T>Excel</T></button>
    </span>
  )
}

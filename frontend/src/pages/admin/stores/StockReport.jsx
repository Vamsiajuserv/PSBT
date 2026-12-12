import React, { useMemo } from 'react'
import { StoresAPI } from '../../../api/client.js'
import { tr } from '../../../i18n/LanguageContext.jsx'
import { ReportsView } from '../Reports.jsx'
import { useStoresMeta } from './shared.jsx'

// Stores → Stock Reports (client, 2026-12-12): the same screen as Reports — a list of reports on the
// left (General Stock · Consumable Stock), a period, Generate, one table with a Total row, PDF / Excel.
// It replaced the two tabs (General / Consumable Stock Report) that stacked several tables and hid
// the detail behind "click an item type". Built by app/stock_reports.py; the same reports are also a
// "Stores Reports" group on the Reports screen.
const SOURCES = [['Donated', 'Donated'], ['Purchased', 'Purchased'], ['Opening & other', 'Opening stock']]

export default function StockReport() {
  const { categories, locations } = useStoresMeta()
  const filters = useMemo(() => [
    { key: 'tagged_type', param: 'category_id', label: 'Item type', all: tr('All item types'),
      options: categories.filter((c) => c.tracking === 'Tagged').map((c) => ({ value: c.id, label: tr(c.name) })) },
    { key: 'consumable_type', param: 'category_id', label: 'Item', all: tr('All items'),
      options: categories.filter((c) => c.tracking === 'Quantity').map((c) => ({ value: c.id, label: tr(c.name) })) },
    { key: 'location', param: 'location_id', label: 'Location', all: tr('All locations'),
      options: locations.map((l) => ({ value: l.id, label: tr(l.name) })) },
    { key: 'source', param: 'source', label: 'Source', all: tr('All sources'),
      options: SOURCES.map(([v, l]) => ({ value: v, label: tr(l) })) },
  ], [categories, locations])
  return (
    <ReportsView api={{ catalog: StoresAPI.stockReportsCatalog, generate: StoresAPI.stockReportsGenerate }}
      title={tr('Stock Reports')} subtitle={tr('Stock in, out and left for any period.')}
      filters={filters} amountRoles={['Admin', 'Administrator', 'Committee', 'Accountant', 'Store Manager']}
      help={<ul className="list-disc pl-4 space-y-0.5">
        <li>{tr('Pick a report on the left and a period, then Generate. Each report has its own PDF / Excel.')}</li>
        <li>{tr('Written off includes pieces kept by the poojari.')}</li>
        <li>{tr('Location: the pieces kept there on the To date. Consumables are not split by location.')}</li>
      </ul>} />
  )
}

import React from 'react'
import { Landmark, CheckCircle2, XCircle } from 'lucide-react'
import MasterScreen from '../../components/admin/MasterScreen.jsx'
import { Pill } from '../../components/admin/ui.jsx'
import { HundiItemsAPI } from '../../api/client.js'
import { tr } from '../../i18n/LanguageContext.jsx'

const TYPE_TONE = { Cash: 'green', Coins: 'amber', 'Foreign Currency': 'blue', Gold: 'amber', Silver: 'gray', Jewellery: 'violet', Valuables: 'orange' }

export default function HundiItemMaster() {
  return <MasterScreen config={{
    title: tr('Hundi Item Master'), subtitle: tr('Configure item categories counted during hundi collection.'),
    api: HundiItemsAPI, entity: 'item', addLabel: tr('Add New Item'), searchPlaceholder: tr('Search by item name or item ID…'),
    statCards: [
      { key: 'total', icon: Landmark, color: '#8a1c1c', bg: 'bg-maroon-50', title: tr('Total Items'), sub: tr('All hundi items') },
      { key: 'active', icon: CheckCircle2, color: '#059669', bg: 'bg-emerald-50', title: tr('Active'), sub: tr('In use') },
      { key: 'inactive', icon: XCircle, color: '#dc2626', bg: 'bg-red-50', title: tr('Inactive'), sub: tr('Not in use') },
    ],
    sortColumns: [
      { key: 'name', label: tr('Item Name'), type: 'text' },
      { key: 'item_type', label: tr('Type'), type: 'text' },
      { key: 'active', label: tr('Status'), type: 'text' },
    ],
    columns: [
      { key: 'code', label: tr('Item ID'), mono: true },
      { key: 'name', label: tr('Item Name'), strong: true, person: true },
      { key: 'item_type', label: tr('Type'), render: (r) => (r.item_type ? <Pill tone={TYPE_TONE[r.item_type] || 'gray'}>{tr(r.item_type)}</Pill> : '—') },
      { key: 'unit', label: tr('Unit / Measurement'), render: (r) => tr(r.unit || '—') },
    ],
    fields: [
      { k: 'name', label: tr('Item Name (English)'), type: 'name', required: true },
      { k: 'name_te', label: tr('Item Name (Telugu)'), type: 'text', placeholder: 'వస్తువు పేరు' },
      { k: 'item_type', label: tr('Item Type'), type: 'select', required: true, options: ['Cash', 'Coins', 'Foreign Currency', 'Gold', 'Silver', 'Jewellery', 'Valuables'] },
      { k: 'unit', label: tr('Unit / Measurement'), type: 'select', options: ['Amount', 'Count', 'Grams'] },
      { k: 'description', label: tr('Description'), type: 'textarea' },
      { k: 'active', label: tr('Status'), type: 'active' },
    ],
  }} />
}

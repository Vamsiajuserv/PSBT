import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bell, Sparkles, ArrowRight, Clock, Moon } from 'lucide-react'
import { Badge, MinimalBanner, SectionTitle } from '../../components/common/UI.jsx'
import { useSite } from '../../lib/SiteContext.jsx'
import { PublicAPI } from '../../api/client.js'
import { useLang, useContentText, tr, stamp } from '../../i18n/LanguageContext.jsx'

// Festival dates are not listed (2026-12-10): the temple takes them from outside calendars, so the
// cards show the usual month. Upcoming Pournami days come from the almanac engine (TTD panchangam).
const fmtDay = (s, opts) => stamp(new Date(s + 'T00:00:00').toLocaleDateString('en-GB', { timeZone: 'Asia/Kolkata', ...opts }))

export default function Festivals() {
  const { t, lang } = useLang()
  const te = useContentText()
  const site = useSite()
  const festivals = site?.festivals || []

  // Upcoming Pournami days from the almanac (next 12 months)
  const [almanac, setAlmanac] = useState([])
  useEffect(() => { PublicAPI.almanac().then((r) => setAlmanac(r.items || [])).catch(() => setAlmanac([])) }, [])
  const pournamis = almanac.filter((a) => a.type === 'Pournami').slice(0, 6)
  const nameOf = (a) => (lang === 'te' && a.name_te ? a.name_te : t(a.name))

  const major = festivals.filter((f) => f.major)
  // Weekly Thursday seva gets its own featured palki band below — keep the
  // annual-celebrations grid to actual annual festivals (and a full 4-up row).
  const others = festivals.filter((f) => !f.major && f.month !== 'Weekly')

  return (
    <div className="bg-cream">
      <MinimalBanner title={t('Festivals & Events')} breadcrumb="Home  ›  Festivals" />

      <div className="max-w-7xl mx-auto px-4 py-14">
        {/* ── The three great Shirdi festivals ── */}
        <SectionTitle title={t('The Three Great Festivals of Shirdi')}
          subtitle={t('As at Shirdi itself, Shri Rama Navami, Guru Purnima and Vijayadashami are the principal utsavams of the temple.')} />
        <div className="grid md:grid-cols-3 gap-6 mt-10">
          {major.map((f) => {
            return (
              <div key={f.name} className="card overflow-hidden group border-gold-300 ring-1 ring-gold-200/70">
                <div className="aspect-[16/9] relative overflow-hidden">
                  <img src={f.img} alt={te(f, 'name')} className="w-full h-full object-cover transition-transform duration-500 group-hover:scale-105" loading="lazy" />
                  <div className="absolute inset-0 bg-gradient-to-t from-black/50 via-transparent to-transparent" />
                  <span className="absolute bottom-2 left-3 text-3xl drop-shadow-lg">{f.icon}</span>
                  <span className="absolute top-2 right-2 bg-gold-500 text-maroon-900 text-[0.625rem] max-sm:text-[0.6875rem] font-bold uppercase tracking-wide rounded-full px-2.5 py-0.5">{t('Major Festival')}</span>
                </div>
                <div className="p-5">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-serif text-lg font-bold text-maroon-700">{te(f, 'name')}</h3>
                    <Badge tone="amber">{te(f, 'month')}</Badge>
                  </div>
                  {lang === 'en' && <p className="text-xs text-black font-telugu">{f.nameTe}</p>}
                  <p className="text-sm text-black mt-2 leading-relaxed">{te(f, 'desc')}</p>
                </div>
              </div>
            )
          })}
        </div>

        {/* ── Other celebrations ── */}
        <div className="mt-14">
          <SectionTitle title={t('Celebrations Through the Year')} />
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-5 mt-10">
            {others.map((f) => {
              return (
                <div key={f.name} className="card overflow-hidden group">
                  <div className="aspect-[16/9] relative overflow-hidden">
                    <img src={f.img} alt={te(f, 'name')} className="w-full h-full object-cover transition-transform duration-500 group-hover:scale-105" loading="lazy" />
                    <span className="absolute bottom-2 left-3 text-2xl drop-shadow-lg">{f.icon}</span>
                  </div>
                  <div className="p-4">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="font-serif text-base font-bold text-maroon-700">{te(f, 'name')}</h3>
                      <Badge tone="amber">{te(f, 'month')}</Badge>
                    </div>
                    {lang === 'en' && <p className="text-[0.6875rem] text-black font-telugu">{f.nameTe}</p>}
                    <p className="text-[0.8125rem] text-black mt-1.5 leading-relaxed">{te(f, 'desc')}</p>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {/* ── Pournami dates (Sai Vratam) — from the almanac engine ── */}
      {pournamis.length > 0 && (
        <section className="max-w-6xl mx-auto px-4 pb-14">
          <SectionTitle title={t('Upcoming Pournami')}
            subtitle={t('Sai Vratam is performed on every Pournami. Dates follow the TTD panchangam.')} />
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4 mt-8">
            {pournamis.map((p) => (
              <div key={p.date} className="card p-4 flex items-center gap-4 border-gold-200">
                <div className="w-12 h-12 rounded-full bg-gold-50 border border-gold-200 grid place-items-center text-2xl shrink-0">🌕</div>
                <div className="min-w-0">
                  <div className="font-serif text-lg font-bold text-maroon-700 leading-tight">{fmtDay(p.date, { day: '2-digit', month: 'short', year: 'numeric' })}</div>
                  <div className="text-[0.8125rem] text-black">{fmtDay(p.date, { weekday: 'long' })} · {nameOf(p)}</div>
                </div>
              </div>
            ))}
          </div>
          <div className="text-center mt-6">
            <Link to="/sevas" className="btn-maroon inline-flex"><Moon size={15} /> {t('Book Sai Vratam')} <ArrowRight size={15} /></Link>
          </div>
        </section>
      )}

      {/* ── Thursday palki band — the temple's weekly signature ── */}
      <section className="bg-ivory border-y border-gold-200/60">
        <div className="max-w-6xl mx-auto px-4 py-14 grid lg:grid-cols-2 gap-10 items-center">
          <div className="rounded-2xl overflow-hidden border-4 border-gold-300 shadow-card">
            <img src="/images/festivals/palki.jpg" alt={tr("Palki seva")} className="w-full object-cover aspect-[16/10]" loading="lazy" />
          </div>
          <div>
            <div className="font-display text-xs uppercase tracking-[0.2em] text-gold-600 flex items-center gap-2">
              <Bell size={14} /> {t('Every Thursday')} <span className="h-px w-10 bg-gold-400" />
            </div>
            <h2 className="font-serif text-3xl font-bold text-maroon-700 mt-3 leading-tight">{t("Baba's Palki Yatra")}</h2>
            <p className="text-black text-sm leading-relaxed mt-4">
              {t("Thursday is Baba's day. Every Thursday evening at 7:30 PM, Baba's palki is carried on devotees' shoulders through Dwarakapuri Colony and Hindi Colony to the singing of bhajans, returning to the temple for aarti and prasadam distribution. Devotees from across Hyderabad join this weekly procession.")}
            </p>
            <div className="flex flex-wrap gap-3 mt-6">
              <span className="inline-flex items-center gap-1.5 bg-maroon-50 text-maroon-700 text-xs font-semibold rounded-full px-3 py-1.5"><Clock size={13} /> {tr('7:30 PM every Thursday')}</span>
              <span className="inline-flex items-center gap-1.5 bg-gold-50 text-gold-700 text-xs font-semibold rounded-full px-3 py-1.5"><Sparkles size={13} /> {t('Bhajans · Aarti · Prasadam')}</span>
            </div>
          </div>
        </div>
      </section>

      {/* ── CTA ── */}
      <section className="max-w-4xl mx-auto px-4 py-12 text-center">
        <h3 className="font-serif text-2xl font-bold text-maroon-700">{t('Take Part in a Festival')}</h3>
        <p className="text-sm text-black mt-2 max-w-xl mx-auto">
          {t('Festival poojas can be booked at the temple counter, and annadanam may be sponsored for any festival day.')}
        </p>
        <div className="flex flex-wrap justify-center gap-3 mt-6">
          <Link to="/sevas" className="btn-maroon">{t('View Festival Poojas')} <ArrowRight size={15} /></Link>
          <Link to="/annadanam" className="btn-primary">{t('Sponsor Annadanam')} <ArrowRight size={15} /></Link>
        </div>
      </section>
    </div>
  )
}

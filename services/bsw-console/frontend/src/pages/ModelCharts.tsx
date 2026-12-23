import { type PointerEvent, useState } from 'react'
import { usePlaceText } from '../places'
import type { ModelMisfit, ModelResult, ModelStation } from '../types'

const W = 760
const H = 320
const PAD = { left: 56, right: 16, top: 14, bottom: 42 }

/** Round tick values covering lo to hi, about `n` of them. */
export function ticks(lo: number, hi: number, n = 6): number[] {
  const raw = (hi - lo) / n || 1
  const p = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((k) => k * p).find((s) => s >= raw) ?? raw
  const out: number[] = []
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-9; k++) out.push(Number((k * step).toPrecision(12)))
  return out
}

type Scale = (v: number) => number
const scale = (a: number, b: number, from: number, to: number): Scale => (v) => from + ((v - a) / (b - a || 1)) * (to - from)

/** An SVG line that breaks where a value is missing. */
export function path(xs: number[], ys: (number | null)[], x: Scale, y: Scale): string {
  let pen = false
  return xs.map((v, i) => {
    const w = ys[i]
    if (w == null) { pen = false; return '' }
    const c = `${pen ? 'L' : 'M'}${x(v).toFixed(1)} ${y(w).toFixed(1)}`
    pen = true
    return c
  }).join('')
}

function Axes({ x, y, xt, yt, xLabel, yLabel }: { x: Scale; y: Scale; xt: number[]; yt: number[]; xLabel: string; yLabel: string }) {
  return (
    <g fontSize="12" fill="var(--muted)">
      {yt.map((t) => (
        <g key={t}>
          <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--line2)" />
          <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end">{t}</text>
        </g>
      ))}
      {xt.map((t) => <text key={t} x={x(t)} y={H - PAD.bottom + 18} textAnchor="middle">{t}</text>)}
      <text x={(PAD.left + W - PAD.right) / 2} y={H - 6} textAnchor="middle">{xLabel}</text>
      <text x={14} y={(PAD.top + H - PAD.bottom) / 2} textAnchor="middle" transform={`rotate(-90 14 ${(PAD.top + H - PAD.bottom) / 2})`}>{yLabel}</text>
    </g>
  )
}

/** The value of `xs` nearest the pointer, in chart units. */
function nearest(e: PointerEvent<SVGSVGElement>, xs: number[], x: Scale): number {
  const box = e.currentTarget.getBoundingClientRect()
  const px = ((e.clientX - box.left) / (box.width || W)) * W
  return xs.reduce((best, v, i) => (Math.abs(x(v) - px) < Math.abs(x(xs[best]) - px) ? i : best), 0)
}

export const Line = ({ dashed, colour }: { dashed?: boolean; colour: string }) => (
  <svg width="26" height="8" aria-hidden="true"><line x1="0" x2="26" y1="4" y2="4" stroke={colour} strokeWidth="2" strokeDasharray={dashed ? '6 4' : undefined} /></svg>
)

/** Velocity along the fault against distance from it: every station used, and the fitted models. */
export function ProfileChart({ stations, curve }: { stations: ModelStation[]; curve?: Extract<ModelResult, { state: 'fitted' }>['curve'] }) {
  const [at, setAt] = useState<number | null>(null)
  const placeText = usePlaceText()
  if (!stations.length) return null
  const xs = stations.map((s) => s.x_km)
  const lows = [...stations.map((s) => s.v - s.sigma), ...(curve ? [...curve.locked, ...curve.creep] : [])]
  const highs = [...stations.map((s) => s.v + s.sigma), ...(curve ? [...curve.locked, ...curve.creep] : [])]
  const [x0, x1] = [Math.min(0, ...xs), Math.max(0, ...xs)]
  const [y0, y1] = [Math.min(...lows), Math.max(...highs)]
  const mx = (x1 - x0 || 1) * 0.04
  const my = (y1 - y0 || 1) * 0.06
  const x = scale(x0 - mx, x1 + mx, PAD.left, W - PAD.right)
  const y = scale(y0 - my, y1 + my, H - PAD.bottom, PAD.top)
  const s = at === null ? null : stations[at]
  return (
    <div className="stack">
      {curve && (
        <div className="legend">
          <span><Line colour="var(--accent)" /> Locked fault</span>
          <span><Line dashed colour="var(--eq)" /> Creeping fault</span>
          <span>● Station, ± 1σ</span>
        </div>
      )}
      <div className="scroll"><svg viewBox={`0 0 ${W} ${H}`} style={{ display: 'block', width: '100%', minWidth: 560, maxWidth: 900, height: 'auto' }} role="img"
        aria-label={`Velocity along the fault for ${stations.length} stations, by distance from the fault`}
        onPointerMove={(e) => setAt(nearest(e, xs, x))} onPointerLeave={() => setAt(null)}>
        <Axes x={x} y={y} xt={ticks(x0 - mx, x1 + mx, 8)} yt={ticks(y0 - my, y1 + my)} xLabel="Distance from the mapped fault, km" yLabel="Velocity along the fault, mm/yr" />
        <line x1={x(0)} x2={x(0)} y1={PAD.top} y2={H - PAD.bottom} stroke="var(--ctl)" />
        <text x={x(0) + 5} y={PAD.top + 10} fontSize="12" fill="var(--muted)">mapped fault</text>
        {curve && <path d={path(curve.x_km, curve.creep, x, y)} fill="none" stroke="var(--eq)" strokeWidth="2" strokeDasharray="6 4" />}
        {curve && <path d={path(curve.x_km, curve.locked, x, y)} fill="none" stroke="var(--accent)" strokeWidth="2" />}
        {stations.map((p, i) => (
          <g key={p.station} data-station={p.station}>
            <line x1={x(p.x_km)} x2={x(p.x_km)} y1={y(p.v - p.sigma)} y2={y(p.v + p.sigma)} stroke="var(--ink2)" />
            <circle cx={x(p.x_km)} cy={y(p.v)} r={i === at ? 6 : 4} fill="var(--ink)" stroke="var(--panel)" strokeWidth="2" />
          </g>
        ))}
      </svg></div>
      <p className="mono" style={{ fontSize: 12, minHeight: '1.4em' }}>
        {s ? `${placeText(s.station)} · ${s.x_km.toFixed(1)} km · ${s.v.toFixed(1)} ± ${s.sigma.toFixed(1)} mm/yr` : ''}
      </p>
    </div>
  )
}

/** Misfit at each locking depth, with the regional trend and without. */
export function MisfitChart({ m, held }: { m: ModelMisfit; held: number | null }) {
  const [at, setAt] = useState<number | null>(null)
  const all = [...m.chi2, ...m.chi2_no_trend].filter((v): v is number => v != null)
  if (!all.length) return null
  const top = Math.max(...all)
  const x = scale(0, Math.max(...m.depth), PAD.left, W - PAD.right)
  const y = scale(0, top * 1.05 || 1, H - PAD.bottom, PAD.top)
  const num = (v: number | null) => (v == null ? '—' : v.toFixed(1))
  return (
    <div className="stack">
      <div className="legend">
        <span><Line colour="var(--accent)" /> With the regional trend</span>
        <span><Line dashed colour="var(--eq)" /> Without it</span>
      </div>
      <div className="scroll"><svg viewBox={`0 0 ${W} ${H}`} style={{ display: 'block', width: '100%', minWidth: 560, maxWidth: 900, height: 'auto' }} role="img" aria-label="Misfit at each locking depth"
        onPointerMove={(e) => setAt(nearest(e, m.depth, x))} onPointerLeave={() => setAt(null)}>
        <Axes x={x} y={y} xt={ticks(0, Math.max(...m.depth), 8)} yt={ticks(0, top * 1.05)} xLabel="Locking depth, km" yLabel="Misfit (chi-square)" />
        {held !== null && (
          <>
            <line x1={x(held)} x2={x(held)} y1={PAD.top} y2={H - PAD.bottom} stroke="var(--ctl)" />
            <text x={x(held) + 5} y={H - PAD.bottom - 8} fontSize="12" fill="var(--muted)">held here</text>
          </>
        )}
        <path d={path(m.depth, m.chi2_no_trend, x, y)} fill="none" stroke="var(--eq)" strokeWidth="2" strokeDasharray="6 4" />
        <path d={path(m.depth, m.chi2, x, y)} fill="none" stroke="var(--accent)" strokeWidth="2" />
        {at !== null && <line x1={x(m.depth[at])} x2={x(m.depth[at])} y1={PAD.top} y2={H - PAD.bottom} stroke="var(--ink2)" />}
      </svg></div>
      <p className="mono" style={{ fontSize: 12, minHeight: '1.4em' }}>
        {at !== null && `${m.depth[at]} km · with trend: misfit ${num(m.chi2[at])}, rate ${num(m.rate[at])} mm/yr · without: misfit ${num(m.chi2_no_trend[at])}, rate ${num(m.rate_no_trend[at])} mm/yr`}
      </p>
    </div>
  )
}

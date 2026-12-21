/** Gráficos SVG propios (sin librerías): anillo de porcentaje y barras horizontales. */

interface RingGaugeProps {
  /** 0-100. */
  value: number
  label: string
}

export function RingGauge({ value, label }: RingGaugeProps) {
  const clamped = Math.min(100, Math.max(0, value))
  const radius = 36
  const circumference = 2 * Math.PI * radius
  return (
    <svg
      viewBox="0 0 100 100"
      role="img"
      aria-label={`${label}: ${clamped.toLocaleString("es-AR", { maximumFractionDigits: 1 })}%`}
      className="size-24 shrink-0"
    >
      <circle cx="50" cy="50" r={radius} fill="none" strokeWidth="10" className="stroke-muted" />
      <circle
        cx="50"
        cy="50"
        r={radius}
        fill="none"
        strokeWidth="10"
        strokeLinecap="round"
        className="stroke-primary"
        strokeDasharray={`${(clamped / 100) * circumference} ${circumference}`}
        transform="rotate(-90 50 50)"
      />
      <text x="50" y="55" textAnchor="middle" className="fill-foreground text-[18px] font-semibold">
        {Math.round(clamped)}%
      </text>
    </svg>
  )
}

export interface BarDatum {
  key: string
  label: string
  value: number
}

interface BarChartProps {
  title: string
  data: BarDatum[]
  unit?: string
  testId?: string
}

/** Barras horizontales con etiqueta y valor; además expone una tabla accesible oculta. */
export function BarChart({ title, data, unit = "", testId }: BarChartProps) {
  const max = Math.max(...data.map((datum) => datum.value), 0)
  const rowHeight = 28
  const labelWidth = 150
  const chartWidth = 300
  const height = data.length * rowHeight + 4
  return (
    <figure data-testid={testId} className="flex flex-col gap-2">
      <figcaption className="text-sm font-medium">{title}</figcaption>
      <svg
        viewBox={`0 0 ${labelWidth + chartWidth + 70} ${height}`}
        role="img"
        aria-label={title}
        className="w-full"
      >
        {data.map((datum, index) => {
          const y = index * rowHeight + 2
          const width = max > 0 ? (datum.value / max) * chartWidth : 0
          return (
            <g key={datum.key}>
              <text
                x={labelWidth - 8}
                y={y + 16}
                textAnchor="end"
                className="fill-muted-foreground text-[11px]"
              >
                {datum.label.length > 24 ? `${datum.label.slice(0, 23)}…` : datum.label}
              </text>
              <rect
                x={labelWidth}
                y={y + 4}
                width={Math.max(width, datum.value > 0 ? 2 : 0)}
                height={rowHeight - 10}
                rx="3"
                className="fill-primary"
              />
              <text
                x={labelWidth + width + 6}
                y={y + 16}
                className="fill-foreground text-[11px] font-medium"
              >
                {datum.value.toLocaleString("es-AR", { maximumFractionDigits: 2 })}
                {unit ? ` ${unit}` : ""}
              </text>
            </g>
          )
        })}
      </svg>
      <table className="sr-only">
        <caption>{title}</caption>
        <tbody>
          {data.map((datum) => (
            <tr key={datum.key}>
              <th scope="row">{datum.label}</th>
              <td>
                {datum.value} {unit}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}

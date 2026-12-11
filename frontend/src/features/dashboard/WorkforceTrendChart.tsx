import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { DashboardSummary } from "./dashboardApi";

interface WorkforceTrendChartProps {
  data: DashboardSummary["workforceTrend"];
}

function formatPeriod(value: string) {
  const date = new Date(`${value}-01T00:00:00`);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat("en", { month: "short" }).format(date);
}

export default function WorkforceTrendChart({ data }: WorkforceTrendChartProps) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ top: 10, right: 8, left: -18, bottom: 0 }}>
        <defs>
          <linearGradient id="workforceFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#278b69" stopOpacity={0.19} />
            <stop offset="95%" stopColor="#278b69" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} stroke="#edf1f4" />
        <XAxis
          dataKey="period"
          tickFormatter={formatPeriod}
          tickLine={false}
          axisLine={false}
          tick={{ fill: "#82909c", fontSize: 12 }}
          dy={10}
        />
        <YAxis
          allowDecimals={false}
          tickLine={false}
          axisLine={false}
          tick={{ fill: "#82909c", fontSize: 12 }}
        />
        <Tooltip
          labelFormatter={(label) => formatPeriod(String(label))}
          contentStyle={{ border: "1px solid #e8edf0", borderRadius: 10, boxShadow: "0 8px 24px #102a4314" }}
        />
        <Area
          type="monotone"
          dataKey="headcount"
          stroke="#278b69"
          strokeWidth={2.5}
          fill="url(#workforceFill)"
          activeDot={{ r: 5, fill: "#278b69", stroke: "#fff", strokeWidth: 3 }}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

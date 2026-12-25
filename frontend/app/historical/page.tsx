import Dashboard from "../../components/Dashboard";

export default async function HistoricalPage({
  searchParams,
}: {
  searchParams: Promise<{ train?: string }>;
}) {
  const sp = await searchParams;
  return <Dashboard initialTrain={sp.train ?? null} initialTab="trains" initialAutoPlayReplay={Boolean(sp.train)} />;
}

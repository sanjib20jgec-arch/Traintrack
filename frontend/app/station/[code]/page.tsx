import Dashboard from "../../../components/Dashboard";

export default async function StationPage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  return <Dashboard initialStation={decodeURIComponent(code)} initialTab="stations" />;
}

import Dashboard from "../../../components/Dashboard";

export default async function TrainPage({
  params,
}: {
  params: Promise<{ number: string }>;
}) {
  const { number } = await params;
  return <Dashboard initialTrain={decodeURIComponent(number)} />;
}

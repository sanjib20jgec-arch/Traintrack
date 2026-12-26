import { NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";
import seedRaw from "../../../../lib/server/seed_snapshot.json";

export const dynamic = "force-dynamic";

export function GET() {
  const eng = getEngine();
  const routes = (seedRaw as { trains: any[] }).trains.map((t) => {
    const r = eng.routesByTrain.get(t.train_number);
    return {
      train_number: t.train_number,
      train_name: t.train_name,
      category: t.category,
      source: r?.source ?? "schematic",
      points: r?.points ?? [],
    };
  });
  return NextResponse.json({ routes });
}

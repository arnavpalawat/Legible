import { ScreenHeader } from "../components/ui";
import PairedViewer from "../components/viewer/PairedViewer";
import { useApp } from "../state";

export default function PageView() {
  const { report, slug } = useApp();

  if (!report || report.store.slug !== slug) return null;

  return (
    <div className="min-w-0">
      <ScreenHeader
        compact
        title="Your page, side by side"
        subtitle="Predicted gaze (Foveacast) on the left. Where AI shoppers clicked in browser runs on the right."
      />

      <PairedViewer key={slug} report={report} />
    </div>
  );
}

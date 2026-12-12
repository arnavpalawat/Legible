import { ScreenHeader } from "../components/ui";
import PairedViewer from "../components/viewer/PairedViewer";
import { useApp } from "../state";

export default function PageView() {
  const { report, slug } = useApp();

  if (!report || report.store.slug !== slug) return null;

  return (
    <div className="min-w-0 space-y-5">
      <ScreenHeader
        title="How each visitor sees your page"
        subtitle="Compare predicted gaze (Foveacast) with where AI shoppers clicked in browser runs."
      />

      <PairedViewer key={slug} report={report} />
    </div>
  );
}

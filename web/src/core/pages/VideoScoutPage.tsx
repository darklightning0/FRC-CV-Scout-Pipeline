import { useSearchParams } from "react-router-dom";

/**
 * Video Scout: RobotDetector's scout pages (public/scout/index.html, written by src/scout_site.py) inside the app.
 * What each robot did, read from match video (AUTO paths, shooting spots, heat maps, roles), the season from the field
 * results, and the match predictor. ?view=season | predict | team-<number> | match-<key> opens that page.
 */
const VIEWS = /^(season|predict|team-\d+|match-[\w-]+)$/;

export default function VideoScoutPage() {
  const [params] = useSearchParams();
  const view = params.get("view") || "";
  const src = `/scout/index.html${VIEWS.test(view) ? `#${view}` : ""}`;
  return (
    <iframe
      key={src}
      src={src}
      title="Video Scout"
      className="block w-full border-0"
      style={{ marginTop: "3rem", height: "calc(100dvh - 3rem)" }}   // below the app's fixed 3rem header
    />
  );
}

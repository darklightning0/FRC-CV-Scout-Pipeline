import { useSearchParams } from "react-router-dom";

/**
 * Video Scout: RobotDetector's scout pages (public/scout/index.html, written by src/scout_site.py) inside the app.
 * A scouting database: every team with 1-20 ratings, a profile per team (shots, FUEL per period, movement, roles, AUTO, every
 * match), match reports and the predictor. ?view=matches | predict | trust | team-<number> | match-<key> opens that page.
 */
const VIEWS = /^(teams|season|matches|predict|trust|team-\d+|match-[\w-]+)$/;

export default function VideoScoutPage() {
  const [params] = useSearchParams();
  const view = params.get("view") || "";
  const src = `/scout/${VIEWS.test(view) ? `#${view}` : ""}`;
  return (
    <iframe
      key={src}
      src={src}
      title="Video Scout"
      className="block w-full border-0"
      style={{ height: "100dvh" }}   // full screen: the app shows no sidebar or header here
    />
  );
}

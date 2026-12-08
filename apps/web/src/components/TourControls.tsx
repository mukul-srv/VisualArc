"use client";

export type TourUi = {
  status: "playing" | "paused" | "done" | "jumping"; // jumping: reduced motion, one room at a time
  stops: string[]; // room names in visiting order
  unreachable: string[];
  at: number; // the stop shown while jumping
};

type Props = {
  tour: TourUi | null;
  floorName: string | null; // set when the building has more floors than the one toured
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onJump: (stop: number) => void;
};

export function TourControls({ tour, floorName, onStart, onPause, onResume, onStop, onJump }: Props) {
  const live = tour && tour.status !== "done";
  return (
    <div className="glass viewer-tour" role="group" aria-label="Room tour">
      {!live && <button type="button" onClick={onStart}>Start tour</button>}
      {live && (
        <>
          {tour.status === "playing" && <button type="button" onClick={onPause}>Pause tour</button>}
          {tour.status === "paused" && <button type="button" onClick={onResume}>Resume tour</button>}
          {tour.status === "jumping" && (
            <>
              <button type="button" disabled={tour.at === 0} onClick={() => onJump(tour.at - 1)}>Previous room</button>
              <button type="button" disabled={tour.at === tour.stops.length - 1} onClick={() => onJump(tour.at + 1)}>Next room</button>
            </>
          )}
          <button type="button" onClick={onStop}>Stop tour</button>
        </>
      )}
      {tour && (
        <p role="status">
          {tour.status === "jumping"
            ? `Room ${tour.at + 1} of ${tour.stops.length}: ${tour.stops[tour.at]} (reduced motion: no automatic movement)`
            : { playing: "Touring", paused: "Tour paused", done: "Tour finished" }[tour.status]}
        </p>
      )}
      {tour && tour.unreachable.length > 0 && <p>Not reachable through a door: {tour.unreachable.join(", ")}</p>}
      {floorName && <p>The tour covers one floor: {floorName}.</p>}
    </div>
  );
}

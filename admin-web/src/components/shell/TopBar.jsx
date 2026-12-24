import AvailabilityChip from '../ui/AvailabilityChip.jsx';
import QuickSettings from './QuickSettings.jsx';

/* The pass 6 top bar (REPLIT (MAIN) 04 · Top bar): 64 px on the opaque ground
 * with one hairline — which organisation this is and what this Admin may act
 * on, since v1.12.50 one Settings button in place of the sound and
 * notification ones (22 Nov 2026; QuickSettings.jsx), and since v1.12.57
 * whether this Admin is at the console (ADM-71, ADM-72). Restrained: it
 * carries state, never the page's title. */

/* `away` is since when this organisation is away from the console, null while
 * it is available, and undefined where nobody can be (the system account) or
 * the server hasn't said. A phone has room only for the state that matters:
 * "AFK". */
export default function TopBar({
  organization, scope, access, away, phone = false, onAllSettings, onSignOut,
}) {
  return (
    <header className="rpl-topbar">
      <p className="rpl-topbar-context">
        <span className="rpl-topbar-org">{organization}</span>
        {scope && (
          <>
            <span className="rpl-topbar-sep" aria-hidden="true">·</span>
            <span className="rpl-topbar-scope">{scope}</span>
          </>
        )}
      </p>

      <QuickSettings access={access} onAllSettings={onAllSettings} onSignOut={onSignOut} />
      {away !== undefined && (away || !phone) && (
        <AvailabilityChip since={away} short={phone} onClick={onAllSettings} />
      )}
    </header>
  );
}

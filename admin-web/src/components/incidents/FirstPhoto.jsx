import { t } from '../../i18n/i18n.jsx';
import { fireName } from '../../lib/place.js';
import { clock } from '../../lib/requests.js';
import Icon from '../ui/Icon.jsx';
import ZoomablePhoto from '../ui/ZoomablePhoto.jsx';

/* The photo a fire was reported with, to enlarge with a click: `report` is
 * live/useFirstReport.js's. A shimmer holds its place while it is `reading`,
 * a flame when there is none. */
export default function FirstPhoto({ fire, report, reading }) {
  if (!report) {
    return (
      <span className={`rpl-first-photo${reading ? ' rpl-skel' : ''}`} aria-hidden="true">
        {!reading && <Icon name="fire" />}
      </span>
    );
  }
  const who = report.reporter_name;
  return (
    <ZoomablePhoto
      className="rpl-first-photo"
      src={report.photo_url}
      alt={t('the scene reported by {name}', { name: who || t('a citizen') })}
      caption={[who || t('A citizen'), clock(report.created_at), fireName(fire.designation)].join(' · ')}
    />
  );
}

import { t } from '../i18n/i18n.jsx';

/* What an organization shows who it is with (2 January 2027: "Signed letter"):
 * a private one its SEC certificate, a government office, which has none, a
 * letter that its head signed. Hospitals and fire brigades exist as both, so
 * they say which. The server keeps it as `proof` (app/schemas/affiliate.py). */
export const SEC = 'sec_certificate';
export const LETTER = 'signed_letter';

const OFFICES = ['bfp', 'police', 'barangay'];

/// Whether an organization of this type may be either.
export const mayBeBoth = (agencyType) => agencyType === 'medical' || agencyType === 'fire_volunteer';

/// What it attaches, given what it `chose` where there is a choice.
export function proofFor(agencyType, chose) {
  if (OFFICES.includes(agencyType)) return LETTER;
  return mayBeBoth(agencyType) ? chose : SEC;
}

export const proofName = (proof) => (proof === LETTER ? t('Signed letter') : t('SEC certificate'));

/// Who signs a letter like that.
export function letterHelp(agencyType) {
  return {
    bfp: t('A letter that asks to join RepLiT, on your office’s letterhead, signed by your fire marshal.'),
    police: t('A letter that asks to join RepLiT, on your office’s letterhead, signed by your chief of police.'),
    medical: t('A letter that asks to join RepLiT, on your hospital’s letterhead, signed by its director.'),
  }[agencyType] ?? t('A letter that asks to join RepLiT, on your barangay’s letterhead, signed by your barangay captain.');
}

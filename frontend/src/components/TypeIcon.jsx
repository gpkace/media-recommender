import { TYPE_LABELS } from '../format'

// The picture for a media type: frontend/public/icons/<type>.png.
// alt="" because the badge next to it already says the type in words.
export default function TypeIcon({ type, large = false }) {
  if (!TYPE_LABELS[type]) return null   // unknown type: no picture
  return <img className={`type-icon ${type} ${large ? 'large' : ''}`} src={`${import.meta.env.BASE_URL}icons/${type}.png`} alt="" />
}

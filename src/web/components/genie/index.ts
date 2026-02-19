/**
 * Genie Components - Magical Conference Room
 * 
 * A collection of components for creating a multi-participant conference
 * experience with Disney-Genie-inspired avatars and draggable layouts.
 */

// Main components
export { GenieLamp } from './GenieLamp';
export { GenieAvatar } from './GenieAvatar';
export { MagicalConferenceRoom } from './MagicalConferenceRoom';
export { ConferenceRoomLayout } from './ConferenceRoomLayout';
export { MagicalBackdrop } from './MagicalBackdrop';
export { ParticipantTile } from './ParticipantTile';

// Types (re-exported for convenience)
export type {
  GenieLampProps,
  GenieAvatarProps,
  MagicalConferenceRoomProps,
  ConferenceRoomLayoutProps,
  MagicalBackdropProps,
  ParticipantTileProps,
  ConferenceParticipant,
  LocalParticipant,
  GenieColorTheme,
  GenieSize,
  RoomTheme,
  LayoutType,
  LayoutConfig,
  GenieTheme,
  AvatarAssets,
} from '@/types/genie';

// Constants and utilities (re-exported for convenience)
export {
  GENIE_THEMES,
  GENIE_SIZES,
  getLayoutConfig,
  getRoomThemeColors,
} from '@/types/genie';

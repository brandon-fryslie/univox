/**
 * Type definitions for Magical Conference Room / Genie components
 */

// Color themes for different genie expertise areas
export type GenieColorTheme = 'blue' | 'purple' | 'teal' | 'pink' | 'gold';

// Size variants for genie avatars
export type GenieSize = 'sm' | 'md' | 'lg' | 'xl';

// Room backdrop themes
export type RoomTheme = 'magical-lab' | 'cloud-palace' | 'starlight';

// Layout configurations based on participant count
export type LayoutType = 'single' | 'split' | 'grid-2x2' | 'masonry';

/**
 * Theme configuration for a genie
 */
export interface GenieTheme {
  primary: string;
  secondary: string;
  glow: string;
  expertise: string;
}

/**
 * Props for the GenieAvatar component
 */
export interface GenieAvatarProps {
  /** Whether the genie is currently speaking (triggers lip-sync) */
  isSpeaking: boolean;
  /** Display name of the genie */
  name: string;
  /** Expertise label (e.g., "Genie of Biology") */
  expertise?: string;
  /** Color theme for the genie */
  colorTheme?: GenieColorTheme;
  /** Size of the avatar */
  size?: GenieSize;
  /** URL for custom avatar asset (Lottie/GIF placeholder) */
  avatarUrl?: string;
  /** Whether the genie is in listening state */
  isListening?: boolean;
  /** Additional CSS classes */
  className?: string;
}

/**
 * Props for the GenieLamp component
 */
export interface GenieLampProps {
  /** Whether the conference room is currently open */
  isOpen: boolean;
  /** Callback when lamp is clicked/toggled */
  onToggle: () => void;
  /** Shared layoutId for morphing animation */
  layoutId?: string;
  /** Number of unread notifications to display */
  hasNotifications?: number;
  /** Additional CSS classes */
  className?: string;
}

/**
 * Props for the MagicalConferenceRoom component
 */
export interface MagicalConferenceRoomProps {
  /** Whether the room is open/visible */
  isOpen: boolean;
  /** Callback to close the room */
  onClose: () => void;
  /** Shared layoutId for morphing animation */
  layoutId?: string;
  /** Initial position on screen */
  defaultPosition?: { x: number; y: number };
  /** Initial size of the room */
  defaultSize?: { width: number | string; height: number | string };
  /** Minimum size constraints */
  minSize?: { width: number; height: number };
  /** Maximum size constraints */
  maxSize?: { width: number; height: number };
  /** List of conference participants */
  participants: ConferenceParticipant[];
  /** Local user participant */
  localParticipant: LocalParticipant;
  /** Room theme */
  roomTheme?: RoomTheme;
  /** Additional CSS classes */
  className?: string;
}

/**
 * Props for the ConferenceRoomLayout component
 */
export interface ConferenceRoomLayoutProps {
  /** List of conference participants */
  participants: ConferenceParticipant[];
  /** Local user participant */
  localParticipant: LocalParticipant;
  /** Room theme for backdrop */
  roomTheme?: RoomTheme;
  /** Additional CSS classes */
  className?: string;
}

/**
 * Props for the MagicalBackdrop component
 */
export interface MagicalBackdropProps {
  /** Theme variant for the backdrop */
  theme: RoomTheme;
  /** Whether to show animated particles */
  showParticles?: boolean;
  /** Additional CSS classes */
  className?: string;
}

/**
 * Props for the ParticipantTile component
 */
export interface ParticipantTileProps {
  /** Participant data */
  participant: ConferenceParticipant | LocalParticipant;
  /** Whether this is the local user */
  isLocal?: boolean;
  /** Layout type affecting tile sizing */
  layoutType: LayoutType;
  /** Additional CSS classes */
  className?: string;
}

/**
 * Conference participant (remote)
 */
export interface ConferenceParticipant {
  id: string;
  name: string;
  expertise: string;
  isSpeaking: boolean;
  hasCamera: boolean;
  isCameraOn: boolean;
  stream?: MediaStream;
  avatarColor: GenieColorTheme;
  avatarUrl?: string;
}

/**
 * Local user participant
 */
export interface LocalParticipant {
  id: string;
  name: string;
  isSpeaking: boolean;
  hasCamera: boolean;
  isCameraOn: boolean;
  stream?: MediaStream;
}

/**
 * Layout configuration based on participant count
 */
export interface LayoutConfig {
  gridCols: number;
  aspectRatio: string;
  layout: LayoutType;
}

/**
 * Asset types for avatar customization
 */
export interface AvatarAssets {
  lottie?: {
    idle?: string;
    speaking?: string;
    listening?: string;
  };
  gif?: {
    idle?: string;
    speaking?: string;
    listening?: string;
  };
  svg?: {
    default: string;
  };
}

/**
 * Extended conference state for magical conference room
 */
export interface MagicalConferenceState {
  // Window state
  isRoomOpen: boolean;
  roomPosition: { x: number; y: number };
  roomSize: { width: number | string; height: number | string };
  isRoomExpanded: boolean;
  isRoomFullscreen: boolean;
  
  // Participant expertise mapping
  participantExpertise: Record<string, string>;
  
  // Actions
  openRoom: () => void;
  closeRoom: () => void;
  toggleRoomExpand: () => void;
  toggleRoomFullscreen: () => void;
  setRoomPosition: (pos: { x: number; y: number }) => void;
  setRoomSize: (size: { width: number | string; height: number | string }) => void;
  setParticipantExpertise: (participantId: string, expertise: string) => void;
}

/**
 * Predefined genie themes by color
 */
export const GENIE_THEMES: Record<GenieColorTheme, GenieTheme> = {
  blue: {
    primary: '#4F46E5',
    secondary: '#818CF8',
    glow: 'rgba(79, 70, 229, 0.6)',
    expertise: 'Genie of Knowledge'
  },
  purple: {
    primary: '#7C3AED',
    secondary: '#A78BFA',
    glow: 'rgba(124, 58, 237, 0.6)',
    expertise: 'Genie of Wisdom'
  },
  teal: {
    primary: '#0D9488',
    secondary: '#2DD4BF',
    glow: 'rgba(13, 148, 136, 0.6)',
    expertise: 'Genie of Nature'
  },
  pink: {
    primary: '#DB2777',
    secondary: '#F472B6',
    glow: 'rgba(219, 39, 119, 0.6)',
    expertise: 'Genie of Creativity'
  },
  gold: {
    primary: '#D97706',
    secondary: '#FBBF24',
    glow: 'rgba(217, 119, 6, 0.6)',
    expertise: 'Genie of Fortune'
  }
};

/**
 * Size configurations for genie avatars
 */
export const GENIE_SIZES: Record<GenieSize, { width: number; height: number }> = {
  sm: { width: 64, height: 64 },
  md: { width: 96, height: 96 },
  lg: { width: 128, height: 128 },
  xl: { width: 160, height: 160 }
};

/**
 * Get layout configuration based on participant count
 */
export function getLayoutConfig(participantCount: number): LayoutConfig {
  switch (participantCount) {
    case 1:
      return { gridCols: 1, aspectRatio: '16/9', layout: 'single' };
    case 2:
      return { gridCols: 2, aspectRatio: '4/3', layout: 'split' };
    case 3:
    case 4:
      return { gridCols: 2, aspectRatio: '1/1', layout: 'grid-2x2' };
    default:
      return { gridCols: 3, aspectRatio: '4/3', layout: 'masonry' };
  }
}

/**
 * Get theme colors for a room theme
 */
export function getRoomThemeColors(theme: RoomTheme): {
  background: string;
  particleColor: string;
  borderColor: string;
} {
  switch (theme) {
    case 'magical-lab':
      return {
        background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
        particleColor: 'rgba(255, 255, 255, 0.3)',
        borderColor: 'rgba(255, 255, 255, 0.2)'
      };
    case 'cloud-palace':
      return {
        background: 'linear-gradient(180deg, #87CEEB 0%, #E0F6FF 100%)',
        particleColor: 'rgba(255, 255, 255, 0.6)',
        borderColor: 'rgba(255, 255, 255, 0.4)'
      };
    case 'starlight':
      return {
        background: 'linear-gradient(180deg, #0f0c29 0%, #302b63 50%, #24243e 100%)',
        particleColor: 'rgba(255, 255, 200, 0.5)',
        borderColor: 'rgba(255, 255, 255, 0.15)'
      };
    default:
      return {
        background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
        particleColor: 'rgba(255, 255, 255, 0.3)',
        borderColor: 'rgba(255, 255, 255, 0.2)'
      };
  }
}

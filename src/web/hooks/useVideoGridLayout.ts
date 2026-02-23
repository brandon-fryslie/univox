/**
 * Dynamic Video Grid Layout Hook
 *
 * Features:
 * - Automatic layout based on participant count
 * - 2 users: Vertical stack (up/down)
 * - 3-4 users: 2x2 grid
 * - 5+ users: 3x2 or masonry layout
 * - Responsive to container size
 */

import { useMemo } from 'react';
import { useParticipants, useLocalParticipant } from '@livekit/components-react';

export type GridLayoutType = 'vertical' | 'split' | 'grid-2x2' | 'grid-3x2' | 'masonry';

export interface GridLayoutConfig {
  type: GridLayoutType;
  columns: number;
  rows: number;
  aspectRatio: string;
  gap: number;
}

export interface ParticipantTileData {
  id: string;
  identity: string;
  isSpeaking: boolean;
  isLocal: boolean;
  isAgent: boolean;
}

export function useVideoGridLayout() {
  const participants = useParticipants();
  const { localParticipant } = useLocalParticipant();

  const layout = useMemo<GridLayoutConfig>(() => {
    // Count includes local participant + remote participants
    const remoteCount = participants.length;
    const totalCount = remoteCount + 1; // +1 for local

    switch (totalCount) {
      case 1:
        return {
          type: 'vertical',
          columns: 1,
          rows: 1,
          aspectRatio: '16/9',
          gap: 16,
        };
      case 2:
        // You + Genie: Vertical stack
        return {
          type: 'vertical',
          columns: 1,
          rows: 2,
          aspectRatio: '16/9',
          gap: 16,
        };
      case 3:
      case 4:
        // 2x2 grid
        return {
          type: 'grid-2x2',
          columns: 2,
          rows: 2,
          aspectRatio: '4/3',
          gap: 16,
        };
      case 5:
      case 6:
        // 3x2 grid
        return {
          type: 'grid-3x2',
          columns: 3,
          rows: 2,
          aspectRatio: '4/3',
          gap: 12,
        };
      default:
        // Masonry for many participants
        return {
          type: 'masonry',
          columns: 3,
          rows: Math.ceil(totalCount / 3),
          aspectRatio: '4/3',
          gap: 12,
        };
    }
  }, [participants.length]);

  const participantTiles = useMemo<ParticipantTileData[]>(() => {
    const tiles: ParticipantTileData[] = [];

    // Add local participant first
    if (localParticipant && localParticipant.sid) {
      tiles.push({
        id: localParticipant.sid,
        identity: localParticipant.identity || 'You',
        isSpeaking: localParticipant.isSpeaking,
        isLocal: true,
        isAgent: false,
      });
    }

    // Add remote participants (filter out local participant - already added above)
    // Note: useParticipants() returns ALL participants including local
    participants.forEach((p) => {
      // Skip local participant to prevent duplicate keys
      if (localParticipant && p.sid === localParticipant.sid) {
        return;
      }
      tiles.push({
        id: p.sid,
        identity: p.identity,
        isSpeaking: p.isSpeaking,
        isLocal: false,
        isAgent: p.identity.includes('agent') || p.identity.includes('bot'),
      });
    });

    return tiles;
  }, [participants, localParticipant]);

  const gridStyles = useMemo(() => {
    return {
      display: 'grid',
      gridTemplateColumns: `repeat(${layout.columns}, 1fr)`,
      gridTemplateRows: `repeat(${layout.rows}, 1fr)`,
      gap: `${layout.gap}px`,
      height: '100%',
      width: '100%',
      padding: `${layout.gap}px`,
    } as React.CSSProperties;
  }, [layout]);

  return {
    layout,
    participantTiles,
    gridStyles,
    participantCount: participants.length + 1,
  };
}

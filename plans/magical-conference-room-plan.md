# Magical Conference Room Architecture Plan

## Overview

This plan upgrades the Context-Aware UI to support a multi-participant "Magical Conference Room" with Disney-Genie-inspired avatars, draggable layouts, and smooth Framer Motion transitions.

---

## Architecture Diagram

```mermaid
graph TB
    subgraph GenieConferenceSystem
        GL[GenieLamp Trigger<br/>layoutId: genie-lamp]
        CR[MagicalConferenceRoom<br/>layoutId: genie-lamp]
        GA[GenieAvatar<br/>per participant]
        GR[GenieRoom<br/>dynamic grid]
    end
    
    subgraph AnimationLayer
        FM[Framer Motion<br/>AnimatePresence]
        LI[layoutId morphing]
        DR[Drag/Resize<br/>react-rnd]
    end
    
    subgraph StateManagement
        CS[useConferenceStore<br/>Zustand]
        PS[Participant State<br/>isSpeaking expertise]
    end
    
    GL -->|Click/Open| CR
    CR -->|Contains| GR
    GR -->|Renders| GA
    FM -->|Animates| GL
    FM -->|Animates| CR
    DR -->|Controls| CR
    CS -->|Provides state| GA
    CS -->|Provides state| GR
```

---

## Component Hierarchy

```mermaid
graph LR
    A[App/Chat Page] --> B[MagicalConferenceRoom]
    B --> C[DraggableContainer]
    C --> D[ConferenceRoomLayout]
    D --> E[MagicalBackdrop]
    D --> F[ParticipantGrid]
    F --> G[GenieAvatar]
    F --> H[GenieAvatar]
    F --> I[UserVideoFeed]
    B --> J[GenieLamp Trigger]
    
    style B fill:#4F46E5,color:#fff
    style G fill:#F97316,color:#fff
    style H fill:#84CC16,color:#000
```

---

## Core Components

### 1. GenieLamp (Trigger Icon - Idle State)

**Location:** `src/web/components/GenieLamp.tsx`

**Purpose:** Floating magical lamp that triggers the conference room expansion.

**Features:**
- Replaces RobotMascot as the entry point
- Gentle floating animation (y: [0, -10, 0])
- Glowing drop-shadow pulse effect
- Click to expand into Conference Room (uses layoutId)

**Animation Specs:**
```typescript
const floatVariants = {
  animate: {
    y: [0, -10, 0],
    transition: {
      duration: 2,
      repeat: Infinity,
      ease: "easeInOut"
    }
  }
};

const glowVariants = {
  animate: {
    filter: [
      "drop-shadow(0 0 8px rgba(249, 115, 22, 0.6))",
      "drop-shadow(0 0 20px rgba(249, 115, 22, 0.9))",
      "drop-shadow(0 0 8px rgba(249, 115, 22, 0.6))"
    ],
    transition: {
      duration: 1.5,
      repeat: Infinity,
      ease: "easeInOut"
    }
  }
};
```

**Interface:**
```typescript
interface GenieLampProps {
  isOpen: boolean;
  onToggle: () => void;
  layoutId?: string;
  hasNotifications?: number;
}
```

---

### 2. GenieAvatar (Speaking Avatar)

**Location:** `src/web/components/GenieAvatar.tsx`

**Purpose:** Disney-Genie-inspired cartoon avatar with lip-sync animation.

**Features:**
- SVG-based cartoon genie character
- Lip-sync animation tied to `isSpeaking` prop
- Idle breathing/smiling state
- Color-coded by expertise domain
- Placeholder support for Lottie/GIF assets

**Visual States:**

| State | Mouth | Body | Glow |
|-------|-------|------|------|
| Idle | Small smile | Gentle breathing | Subtle pulse |
| Speaking | Animated jaw movement | Slight bounce | Bright glow |
| Listening | Slight open | Attentive tilt | Listening ring |

**Animation Specs:**
```typescript
const mouthVariants = {
  idle: { 
    scaleY: 0.3,
    scaleX: 1,
    transition: { duration: 0.3 }
  },
  speaking: {
    scaleY: [0.3, 0.8, 0.4, 0.9, 0.3],
    scaleX: [1, 1.1, 1.05, 1.15, 1],
    transition: {
      duration: 0.5,
      repeat: Infinity,
      ease: "easeInOut"
    }
  }
};

const bodyVariants = {
  idle: {
    y: [0, -3, 0],
    transition: {
      duration: 2,
      repeat: Infinity,
      ease: "easeInOut"
    }
  },
  speaking: {
    y: [0, -5, 0],
    scale: [1, 1.02, 1],
    transition: {
      duration: 0.4,
      repeat: Infinity,
      ease: "easeInOut"
    }
  }
};
```

**Interface:**
```typescript
interface GenieAvatarProps {
  isSpeaking: boolean;
  expertise?: string;      // e.g., "Genie of Biology"
  colorTheme?: 'blue' | 'purple' | 'teal' | 'pink' | 'gold';
  size?: 'sm' | 'md' | 'lg' | 'xl';
  name: string;
  avatarUrl?: string;      // For future Lottie/GIF
  isListening?: boolean;
}
```

**Asset Placeholders:**
```typescript
// Support for future asset types
const AVATAR_ASSETS = {
  lottie: {
    idle: '/assets/genie-idle.json',
    speaking: '/assets/genie-speaking.json'
  },
  gif: {
    idle: '/assets/genie-idle.gif',
    speaking: '/assets/genie-speaking.gif'
  },
  svg: {
    default: 'built-in-svg'
  }
} as const;
```

---

### 3. MagicalConferenceRoom (Main Container)

**Location:** `src/web/components/MagicalConferenceRoom.tsx`

**Purpose:** Draggable, resizable container for the conference experience.

**Features:**
- Wraps content in react-rnd for drag/resize
- Shares layoutId with GenieLamp for morphing
- Three size modes: Compact, Expanded, Fullscreen
- Magical Lab backdrop theme
- Expand handle for manual resizing

**Size States:**

| State | Width | Height | Use Case |
|-------|-------|--------|----------|
| Compact | 400px | 300px | Idle/minimized view |
| Expanded | 70% viewport | 80% viewport | Active conference |
| Fullscreen | 100% | 100% | Focus mode |

**Interface:**
```typescript
interface MagicalConferenceRoomProps {
  isOpen: boolean;
  onClose: () => void;
  layoutId?: string;
  defaultPosition?: { x: number; y: number };
  defaultSize?: { width: number | string; height: number | string };
  minSize?: { width: number; height: number };
  maxSize?: { width: number; height: number };
}
```

---

### 4. ConferenceRoomLayout (Dynamic Grid)

**Location:** `src/web/components/ConferenceRoomLayout.tsx`

**Purpose:** Handles dynamic participant grid layout based on count.

**Features:**
- Auto-switch layouts based on participant count
- Side-by-side for 2 participants
- 2x2 grid for 3-4 participants
- Masonry-style for 5+ participants
- Expertise labels for each agent

**Layout Algorithm:**
```typescript
const getLayoutConfig = (participantCount: number): LayoutConfig => {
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
};
```

**Interface:**
```typescript
interface ConferenceRoomLayoutProps {
  participants: ConferenceParticipant[];
  localParticipant: LocalParticipant;
  roomTheme?: 'magical-lab' | 'cloud-palace' | 'starlight';
}

interface ConferenceParticipant {
  id: string;
  name: string;
  expertise: string;
  isSpeaking: boolean;
  hasCamera: boolean;
  stream?: MediaStream;
  avatarColor: GenieColorTheme;
}
```

---

### 5. MagicalBackdrop

**Location:** `src/web/components/MagicalBackdrop.tsx`

**Purpose:** Animated background for the conference room.

**Themes:**
- **Magical Lab:** Purple/pink gradients with bubbling potion effects
- **Cloud Palace:** Soft blues with floating cloud particles
- **Starlight:** Dark blues with twinkling star particles

**Animation Specs:**
```typescript
const backdropVariants = {
  magicalLab: {
    background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
    particles: 'floatingBubbles'
  },
  cloudPalace: {
    background: 'linear-gradient(180deg, #87CEEB 0%, #E0F6FF 100%)',
    particles: 'driftingClouds'
  },
  starlight: {
    background: 'linear-gradient(180deg, #0f0c29 0%, #302b63 50%, #24243e 100%)',
    particles: 'twinklingStars'
  }
};
```

---

## State Management Updates

### Extended Conference Store

```typescript
// Add to useConferenceStore.ts

interface MagicalConferenceState {
  // Window state
  isRoomOpen: boolean;
  roomPosition: { x: number; y: number };
  roomSize: { width: number | string; height: number | string };
  isRoomExpanded: boolean;
  isRoomFullscreen: boolean;
  
  // Participant expertise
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
```

---

## layoutId Transition Strategy

### Morphing Flow

```mermaid
sequenceDiagram
    participant U as User
    participant GL as GenieLamp
    participant FM as Framer Motion
    participant CR as ConferenceRoom
    
    U->>GL: Clicks lamp
    GL->>FM: Trigger layoutId morph
    FM->>FM: Shared layoutId: "genie-conference"
    FM->>CR: Smooth expansion animation
    CR->>U: Shows conference room
    Note over CR: Room expands from lamp position
    
    U->>CR: Clicks close
    CR->>FM: Reverse morph
    FM->>GL: Contracts back to lamp
    GL->>U: Shows floating lamp
```

**Implementation:**
```typescript
// Both components share the same layoutId
<motion.div layoutId="genie-conference">
  {/* GenieLamp or ConferenceRoom content */}
</motion.div>
```

---

## Draggable & Resizable Implementation

### Using react-rnd

```typescript
import { Rnd } from 'react-rnd';

const DraggableConferenceRoom: React.FC = () => {
  return (
    <Rnd
      default={{
        x: window.innerWidth - 450,
        y: window.innerHeight - 350,
        width: 400,
        height: 300
      }}
      minWidth={320}
      minHeight={240}
      maxWidth={window.innerWidth - 40}
      maxHeight={window.innerHeight - 40}
      bounds="window"
      dragHandleClassName="conference-header"
      resizeHandleClasses={{
        bottomRight: 'resize-handle'
      }}
    >
      <motion.div layoutId="genie-conference">
        {/* Conference content */}
      </motion.div>
    </Rnd>
  );
};
```

### Expand Handle Design

```typescript
// Bottom-right corner expand handle
const ExpandHandle = () => (
  <motion.div
    className="absolute bottom-2 right-2 w-6 h-6 cursor-se-resize"
    whileHover={{ scale: 1.2 }}
    whileTap={{ scale: 0.9 }}
  >
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor">
      <path d="M21 15v6h-6M21 8V3h-6M3 15v6h6M3 8V3h6" strokeWidth="2" />
    </svg>
  </motion.div>
);
```

---

## File Structure

```
src/web/components/
├── genie/
│   ├── GenieLamp.tsx              # Floating trigger icon
│   ├── GenieAvatar.tsx            # Speaking avatar component
│   ├── GenieAvatarSVG.tsx         # SVG genie graphics
│   ├── GenieRoom.tsx              # Main conference container
│   ├── ConferenceRoomLayout.tsx   # Dynamic grid layout
│   ├── MagicalBackdrop.tsx        # Animated backgrounds
│   ├── ParticipantTile.tsx        # Individual participant card
│   └── index.ts                   # Barrel export
├── MagicalConferenceRoom.tsx      # Main orchestrator
└── [existing components...]

src/web/hooks/
├── useMagicalConference.ts        # Conference logic hook
├── useDragConstraints.ts          # Drag boundary management
└── [existing hooks...]

src/web/types/
├── genie.ts                       # Genie-related types
└── [existing types...]

public/assets/
├── genie/
│   ├── idle.svg                   # Static assets
│   ├── speaking.svg
│   ├── lottie/                    # Future Lottie files
│   │   ├── genie-idle.json
│   │   └── genie-speaking.json
│   └── gifs/                      # Future GIF files
│       ├── genie-idle.gif
│       └── genie-speaking.gif
```

---

## Color Themes (Genie Variants)

```typescript
const GENIE_THEMES = {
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
} as const;
```

---

## Animation Timing Specifications

| Animation | Duration | Easing | Delay |
|-----------|----------|--------|-------|
| Lamp float | 2000ms | easeInOut | 0ms |
| Lamp glow pulse | 1500ms | easeInOut | 0ms |
| Morph expand | 400ms | spring(300, 30) | 0ms |
| Mouth speaking | 500ms | easeInOut | infinite |
| Body breathing | 2000ms | easeInOut | infinite |
| Grid item enter | 300ms | spring(300, 25) | stagger 100ms |
| Resize handle hover | 200ms | easeOut | 0ms |
| Backdrop particle | 8000ms | linear | random |

---

## Implementation Phases

### Phase 1: Core Genie Components
- [ ] Create GenieLamp with floating animation
- [ ] Create GenieAvatar with lip-sync
- [ ] Create GenieAvatarSVG graphics
- [ ] Set up basic layoutId structure

### Phase 2: Conference Room Layout
- [ ] Create MagicalConferenceRoom container
- [ ] Implement react-rnd integration
- [ ] Create ConferenceRoomLayout with dynamic grid
- [ ] Create MagicalBackdrop themes

### Phase 3: Integration & State
- [ ] Update useConferenceStore with new state
- [ ] Create useMagicalConference hook
- [ ] Integrate with existing LiveKit setup
- [ ] Wire up isSpeaking to avatar animations

### Phase 4: Polish & Assets
- [ ] Add particle effects to backdrop
- [ ] Implement expertise labels
- [ ] Create expand/collapse animations
- [ ] Add resize constraints and snap points

### Phase 5: Asset Placeholders
- [ ] Document Lottie integration points
- [ ] Create GIF fallback structure
- [ ] Add asset loading states
- [ ] Create asset configuration system

---

## Usage Example

```typescript
// In page component
import { MagicalConferenceRoom, GenieLamp } from '@/components/genie';
import { useMagicalConference } from '@/hooks/useMagicalConference';

export default function ChatPage() {
  const { isOpen, toggle, participants } = useMagicalConference();
  
  return (
    <div className="relative h-screen">
      {/* Main content (questionnaire, etc.) */}
      <MainContent />
      
      {/* Magical Conference Room */}
      <AnimatePresence mode="wait">
        {isOpen ? (
          <MagicalConferenceRoom
            key="conference"
            layoutId="genie-conference"
            isOpen={isOpen}
            onClose={() => toggle(false)}
            participants={participants}
          />
        ) : (
          <GenieLamp
            key="lamp"
            layoutId="genie-conference"
            isOpen={isOpen}
            onToggle={() => toggle(true)}
            hasNotifications={3}
          />
        )}
      </AnimatePresence>
    </div>
  );
}
```

---

## Accessibility Considerations

- Keyboard navigation for drag/resize operations
- Screen reader announcements for participant speaking state
- Reduced motion support for all animations
- High contrast mode for genie avatars
- Focus management when room opens/closes

---

## Performance Optimizations

- Use `will-change: transform` on animated elements
- Lazy load Lottie/GIF assets only when needed
- Debounce resize operations
- Use `layout` prop sparingly for performance
- Implement virtual scrolling for large participant lists

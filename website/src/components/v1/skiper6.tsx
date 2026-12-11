import React, { useState, useRef } from "react";
import { motion, AnimatePresence, useMotionValue, useSpring } from "framer-motion";
import { ArrowUpRight } from "lucide-react";
import { sounds } from "../../utils/sound";

export interface TeamMember {
  name: string;
  image: string;
  role?: string;
  link?: string;
  objectPosition?: string;
}

export interface HoverMemberProps {
  teamMembers: TeamMember[];
  defaultName?: string;
  className?: string;
  backgroundColor?: string;
  textColor?: string;
  hoverTextColor?: string;
  cursorColor?: string;
  sliceImages?: boolean;
  children?: React.ReactNode;
}

export const HoverMember: React.FC<HoverMemberProps> = ({
  teamMembers = [],
  defaultName = "ISHA",
  className = "",
  backgroundColor,
  textColor,
  hoverTextColor = "#dc2626",
  cursorColor = "#dc2626",
  sliceImages = false,
  children,
}) => {
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);
  const [isHoveringRow, setIsHoveringRow] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const rawMouseX = useMotionValue(-120);
  const rawMouseY = useMotionValue(-120);

  const springConfig = { damping: 24, stiffness: 360, mass: 0.45 };
  const cursorX = useSpring(rawMouseX, springConfig);
  const cursorY = useSpring(rawMouseY, springConfig);

  const hoveredMember = hoveredIndex !== null ? teamMembers[hoveredIndex] ?? null : null;
  const activeName = hoveredMember ? hoveredMember.name : defaultName;
  const isHovered = hoveredMember !== null;

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    rawMouseX.set(e.clientX - rect.left);
    rawMouseY.set(e.clientY - rect.top);
  };

  const handleMemberHover = (idx: number) => {
    if (hoveredIndex !== idx) {
      setHoveredIndex(idx);
      setIsHoveringRow(true);
      sounds.playTick();
    }
  };

  const handleRowLeave = () => {
    setHoveredIndex(null);
    setIsHoveringRow(false);
  };

  const handleMemberTap = (idx: number, member: TeamMember) => {
    sounds.playTick();
    if (hoveredIndex !== idx) {
      setHoveredIndex(idx);
      return;
    }
    if (!member.link) return;
    if (member.link.startsWith("http")) {
      window.open(member.link, "_blank", "noreferrer");
    }
  };

  const isCustomTextColor = textColor && (textColor.startsWith("#") || textColor.startsWith("rgb"));
  const isCustomHoverColor =
    hoverTextColor && (hoverTextColor.startsWith("#") || hoverTextColor.startsWith("rgb"));

  const characters = Array.from(activeName);

  return (
    <div
      ref={containerRef}
      onMouseMove={handleMouseMove}
      onMouseLeave={handleRowLeave}
      style={backgroundColor ? { backgroundColor } : undefined}
      className={`relative w-full flex flex-col items-center justify-center select-none ${className}`}
    >
      {/* Solid Red Circular Cursor Follower with White Diagonal Arrow (Skiper6) */}
      <motion.div
        aria-hidden="true"
        style={{
          x: cursorX,
          y: cursorY,
          translateX: "-50%",
          translateY: "-50%",
          backgroundColor: cursorColor,
        }}
        initial={false}
        animate={{
          scale: isHoveringRow && isHovered ? 1 : 0,
          opacity: isHoveringRow && isHovered ? 1 : 0,
        }}
        transition={{ type: "spring", stiffness: 420, damping: 28 }}
        className="pointer-events-none absolute left-0 top-0 z-30 hidden sm:flex h-16 w-16 md:h-20 md:w-20 items-center justify-center rounded-full shadow-xl shadow-red-600/30"
      >
        <ArrowUpRight className="h-6 w-6 md:h-7 md:w-7 text-white stroke-[2.75]" />
      </motion.div>

      {/* Top Row: Compact Square Thumbnails (Skiper6 Strip) */}
      <div
        onMouseLeave={handleRowLeave}
        className="relative z-20 flex flex-wrap items-center justify-center gap-1.5 sm:gap-2 px-4 py-1.5"
      >
        {teamMembers.map((member, idx) => {
          const isThisHovered = hoveredIndex === idx;
          const isAnyHovered = hoveredIndex !== null;

          const cardContent = (
            <motion.div
              initial={false}
              animate={{
                scale: isThisHovered ? 1.35 : isAnyHovered ? 0.94 : 1,
                y: isThisHovered ? -4 : 0,
                opacity: isAnyHovered && !isThisHovered ? 0.55 : 1,
              }}
              transition={{ type: "spring", stiffness: 380, damping: 26 }}
              style={{ zIndex: isThisHovered ? 25 : 1 }}
              className={`relative h-12 w-12 sm:h-14 sm:w-14 md:h-16 md:w-16 overflow-hidden rounded-lg sm:rounded-xl border transition-colors duration-200 ${
                isThisHovered
                  ? "border-red-600/80 shadow-xl shadow-red-600/20"
                  : "border-neutral-900/10 dark:border-white/15 shadow-sm shadow-black/10"
              } bg-neutral-200 dark:bg-neutral-900`}
            >
              <img
                src={member.image}
                alt={member.name}
                draggable={false}
                style={
                  sliceImages
                    ? {
                        width: `${Math.max(1, teamMembers.length) * 100}%`,
                        left: `-${idx * 100}%`,
                        objectPosition: member.objectPosition || "center",
                      }
                    : member.objectPosition
                    ? { objectPosition: member.objectPosition }
                    : undefined
                }
                className={
                  sliceImages
                    ? "absolute inset-y-0 h-full max-w-none object-cover object-center transition-transform duration-500 ease-out select-none pointer-events-none"
                    : "h-full w-full object-cover transition-transform duration-500 ease-out select-none pointer-events-none"
                }
              />
            </motion.div>
          );

          if (member.link && !member.link.startsWith("http")) {
            return (
              <a
                key={member.name + idx}
                href={member.link}
                aria-label={member.name}
                onMouseEnter={() => handleMemberHover(idx)}
                onFocus={() => handleMemberHover(idx)}
                onClick={(e) => {
                  if (hoveredIndex !== idx) {
                    e.preventDefault();
                    handleMemberTap(idx, member);
                  } else {
                    sounds.playTick();
                  }
                }}
                className="relative cursor-pointer focus:outline-none"
              >
                {cardContent}
              </a>
            );
          }

          return (
            <button
              key={member.name + idx}
              type="button"
              aria-label={member.name}
              onMouseEnter={() => handleMemberHover(idx)}
              onFocus={() => handleMemberHover(idx)}
              onClick={() => handleMemberTap(idx, member)}
              className="relative cursor-pointer focus:outline-none bg-transparent border-0 p-0"
            >
              {cardContent}
            </button>
          );
        })}
      </div>

      {/* Giant Display Text matching AboutSection font style & Skiper6 simultaneous per-letter transition */}
      <div className="relative mt-2 sm:mt-3 h-[clamp(6rem,23vw,18.5rem)] w-full max-w-7xl overflow-hidden px-3">
        <AnimatePresence initial={false}>
          <motion.h1
            key={activeName}
            initial="initial"
            animate="animate"
            exit="exit"
            style={{
              fontVariationSettings: '"opsz" 50',
              fontSize:
                characters.length <= 5
                  ? "clamp(5.2rem, 22.5vw, 18rem)"
                  : characters.length <= 7
                  ? "clamp(3.8rem, 17vw, 14rem)"
                  : characters.length <= 8
                  ? "clamp(3.4rem, 15.2vw, 12.8rem)"
                  : "clamp(2.8rem, 12.8vw, 10.8rem)",
              color: isHovered
                ? isCustomHoverColor
                  ? hoverTextColor
                  : undefined
                : isCustomTextColor
                ? textColor
                : undefined,
            }}
            className={`font-sans absolute inset-0 flex items-center justify-center whitespace-nowrap font-black uppercase tracking-tight leading-none ${
              isHovered
                ? !isCustomHoverColor
                  ? hoverTextColor
                  : ""
                : !isCustomTextColor
                ? textColor || "text-neutral-950 dark:text-neutral-100"
                : ""
            }`}
          >
            {characters.map((char, i) => {
              const center = (characters.length - 1) / 2;
              const delay = Math.abs(i - center) * 0.026;
              return (
                <span
                  key={`${activeName}-${i}`}
                  style={{
                    marginRight: i < characters.length - 1 ? "-0.028em" : undefined,
                  }}
                  className="relative inline-block overflow-hidden py-[0.06em]"
                >
                  <motion.span
                    variants={{
                      initial: { y: "115%" },
                      animate: {
                        y: "0%",
                        transition: {
                          duration: 0.42,
                          delay,
                          ease: [0.76, 0, 0.24, 1],
                        },
                      },
                      exit: {
                        y: "-115%",
                        transition: {
                          duration: 0.42,
                          delay,
                          ease: [0.76, 0, 0.24, 1],
                        },
                      },
                    }}
                    className="inline-block will-change-transform"
                  >
                    {char === " " ? "\u00A0" : char}
                  </motion.span>
                </span>
              );
            })}
          </motion.h1>
        </AnimatePresence>
      </div>

      {children}
    </div>
  );
};

export const DemoSkiper6: React.FC = () => {
  const teamMembers: TeamMember[] = [
    {
      name: "ITERATIVE",
      image: "/eyes.jpg",
      link: "/#about",
    },
    {
      name: "SOFTWARE",
      image: "/eyes.jpg",
      link: "/#pipeline",
    },
    {
      name: "HARNESS",
      image: "/eyes.jpg",
      link: "/#cli",
    },
    {
      name: "ARBITRATOR",
      image: "/eyes.jpg",
      link: "/stats",
    },
  ];

  return (
    <HoverMember
      teamMembers={teamMembers}
      defaultName="ISHA"
      hoverTextColor="#dc2626"
      cursorColor="#dc2626"
      sliceImages={true}
    />
  );
};

export default DemoSkiper6;

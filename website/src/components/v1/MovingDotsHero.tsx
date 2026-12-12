import { useEffect, useRef } from "react";
import { motion } from "framer-motion";

interface Dot {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  alpha: number;
  accent: boolean;
}

export function MovingDotsHero() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let animationId = 0;
    const mouse = { x: -9999, y: -9999 };
    const dotCount = 90;
    const dots: Dot[] = [];

    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      canvas.width = rect.width * dpr;
      canvas.height = rect.height * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const initDots = () => {
      dots.length = 0;
      const rect = canvas.getBoundingClientRect();
      for (let i = 0; i < dotCount; i++) {
        dots.push({
          x: Math.random() * rect.width,
          y: Math.random() * rect.height,
          vx: (Math.random() - 0.5) * 0.65,
          vy: (Math.random() - 0.5) * 0.65,
          radius: Math.random() * 2.2 + 1.2,
          alpha: Math.random() * 0.45 + 0.35,
          accent: i % 9 === 0,
        });
      }
    };

    const handleMouseMove = (e: MouseEvent) => {
      const rect = canvas.getBoundingClientRect();
      mouse.x = e.clientX - rect.left;
      mouse.y = e.clientY - rect.top;
    };

    const handleMouseLeave = () => {
      mouse.x = -9999;
      mouse.y = -9999;
    };

    const render = () => {
      const rect = canvas.getBoundingClientRect();
      const isDark = document.documentElement.classList.contains("dark");
      ctx.clearRect(0, 0, rect.width, rect.height);

      const baseDotColor = isDark ? "249, 247, 239" : "17, 17, 17";
      const lineColor = isDark ? "249, 247, 239" : "17, 17, 17";

      for (let i = 0; i < dots.length; i++) {
        const d = dots[i];
        d.x += d.vx;
        d.y += d.vy;

        if (d.x < 0 || d.x > rect.width) d.vx *= -1;
        if (d.y < 0 || d.y > rect.height) d.vy *= -1;

        const dxMouse = d.x - mouse.x;
        const dyMouse = d.y - mouse.y;
        const distMouse = Math.hypot(dxMouse, dyMouse);
        if (distMouse < 130 && distMouse > 0) {
          const force = (130 - distMouse) / 130;
          d.x += (dxMouse / distMouse) * force * 1.4;
          d.y += (dyMouse / distMouse) * force * 1.4;
        }

        ctx.beginPath();
        ctx.arc(d.x, d.y, d.radius, 0, Math.PI * 2);
        ctx.fillStyle = d.accent
          ? `rgba(220, 38, 38, ${Math.min(1, d.alpha + 0.25)})`
          : `rgba(${baseDotColor}, ${d.alpha})`;
        ctx.fill();

        for (let j = i + 1; j < dots.length; j++) {
          const d2 = dots[j];
          const dist = Math.hypot(d.x - d2.x, d.y - d2.y);
          if (dist < 115) {
            ctx.beginPath();
            ctx.moveTo(d.x, d.y);
            ctx.lineTo(d2.x, d2.y);
            ctx.strokeStyle = `rgba(${lineColor}, ${(1 - dist / 115) * 0.14})`;
            ctx.lineWidth = 1;
            ctx.stroke();
          }
        }
      }

      animationId = requestAnimationFrame(render);
    };

    resize();
    initDots();
    render();

    window.addEventListener("resize", resize);
    canvas.addEventListener("mousemove", handleMouseMove);
    canvas.addEventListener("mouseleave", handleMouseLeave);

    return () => {
      cancelAnimationFrame(animationId);
      window.removeEventListener("resize", resize);
      canvas.removeEventListener("mousemove", handleMouseMove);
      canvas.removeEventListener("mouseleave", handleMouseLeave);
    };
  }, []);

  return (
    <section className="relative w-full h-screen min-h-screen overflow-hidden bg-[#F9F7EF] dark:bg-black transition-colors duration-300 flex items-center justify-center pt-16">
      <canvas
        ref={canvasRef}
        className="absolute inset-0 w-full h-full pointer-events-auto"
      />
      <motion.div
        initial={{ opacity: 0, y: 18 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.7, ease: "easeOut" }}
        className="relative z-10 max-w-4xl mx-auto px-6 text-center pointer-events-none select-none"
      >
        <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full border border-neutral-900/15 dark:border-[#F9F7EF]/20 bg-[#F9F7EF]/80 dark:bg-black/70 backdrop-blur-sm mb-6">
          <span className="w-2 h-2 rounded-full bg-red-600 animate-pulse" />
          <span className="text-[11px] font-mono uppercase tracking-[0.2em] text-neutral-800 dark:text-[#F9F7EF]/90">
            79 / 300 SWE-bench Lite · 25 / 100 Verified-mini · $0.00 Inference
          </span>
        </div>
        <h1 className="text-4xl sm:text-6xl md:text-7xl font-black tracking-tight text-neutral-950 dark:text-[#F9F7EF] leading-[1.02]">
          AUTONOMOUS CODE
          <span className="block text-red-600">ARBITRATION.</span>
        </h1>
        <p className="mt-5 max-w-xl mx-auto text-sm sm:text-base text-neutral-700 dark:text-neutral-300 font-mono">
          Multi-candidate tournament · AST pre-check gates · LAYA calibrated verification
        </p>
      </motion.div>
    </section>
  );
}

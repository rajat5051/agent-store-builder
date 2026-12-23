"""Core layout styles: tokens, reset, buttons, header, hero film and marquee."""

CSS_CORE = r"""
:root {
  --ink: #1e1b16;
  --ink-soft: #574f43;
  --ink-deep: #16130f;
  --cream: #f5eee2;
  --sand: #e9dfcd;
  --paper: #fbf7ef;
  --terracotta: #b4552d;
  --terracotta-dark: #8e3f1f;
  --sage: #6e8064;
  --gold: #c99a3f;
  --line: rgba(30, 27, 22, 0.14);
  --serif: "Cormorant Garamond", "Didot", "Bodoni MT", Georgia, "Times New Roman", serif;
  --sans: "Inter", "Helvetica Neue", Arial, sans-serif;
  --radius: 20px;
  --radius-sm: 12px;
  --shadow: 0 24px 70px rgba(20, 17, 13, 0.22);
  --gutter: clamp(20px, 5vw, 56px);
}

*,
*::before,
*::after {
  box-sizing: border-box;
}

html {
  -webkit-text-size-adjust: 100%;
}

@media (prefers-reduced-motion: no-preference) {
  html {
    scroll-behavior: smooth;
  }
}

body {
  margin: 0;
  background: var(--cream);
  color: var(--ink);
  font-family: var(--sans);
  font-size: 16px;
  line-height: 1.6;
  -webkit-font-smoothing: antialiased;
  overflow-x: hidden;
}

h1,
h2,
h3,
h4 {
  margin: 0;
  font-family: var(--serif);
  font-weight: 600;
  letter-spacing: -0.015em;
  line-height: 1.02;
}

p {
  margin: 0;
}

a {
  color: inherit;
}

img,
video,
svg {
  display: block;
  max-width: 100%;
}

button,
input,
select,
textarea {
  font: inherit;
  color: inherit;
}

button {
  cursor: pointer;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

[hidden] {
  display: none !important;
}

::selection {
  background: var(--terracotta);
  color: var(--paper);
}

:focus-visible {
  outline: 2px solid var(--terracotta);
  outline-offset: 3px;
  border-radius: 4px;
}

.hero :focus-visible,
.atelier :focus-visible,
.newsletter :focus-visible,
.site-footer :focus-visible {
  outline-color: #f3d9a4;
}

.skip-link {
  position: fixed;
  top: 12px;
  left: 12px;
  z-index: 200;
  padding: 12px 20px;
  border-radius: 999px;
  background: var(--ink);
  color: var(--paper);
  font-size: 0.78rem;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  text-decoration: none;
  transform: translateY(-180%);
  transition: transform 0.2s ease;
}

.skip-link:focus {
  transform: translateY(0);
}

.eyebrow {
  margin: 0 0 18px;
  color: var(--terracotta);
  font-size: 0.7rem;
  font-weight: 600;
  letter-spacing: 0.28em;
  text-transform: uppercase;
}

.muted {
  color: var(--ink-soft);
}

.button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 14px 26px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-family: var(--sans);
  font-size: 0.74rem;
  font-weight: 600;
  letter-spacing: 0.16em;
  line-height: 1.2;
  text-transform: uppercase;
  text-decoration: none;
  transition: transform 0.2s ease, background 0.2s ease, color 0.2s ease, border-color 0.2s ease;
}

.button:hover {
  transform: translateY(-1px);
}

.button-primary {
  background: var(--ink);
  color: var(--paper);
}

.button-primary:hover {
  background: var(--terracotta-dark);
}

.button-ghost {
  background: transparent;
  border-color: rgba(30, 27, 22, 0.35);
  color: var(--ink);
}

.button-ghost:hover {
  border-color: var(--ink);
  background: rgba(30, 27, 22, 0.05);
}

.button-small {
  padding: 10px 16px;
  font-size: 0.66rem;
  letter-spacing: 0.12em;
}

.text-button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--ink-soft);
  font-size: 0.7rem;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.text-button:hover {
  color: var(--terracotta-dark);
}

.icon-button {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: transparent;
  color: var(--ink);
  transition: background 0.2s ease, border-color 0.2s ease;
}

.icon-button:hover {
  background: rgba(30, 27, 22, 0.06);
  border-color: rgba(30, 27, 22, 0.3);
}

.icon-button[aria-pressed="true"] {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--paper);
}

.icon-button[aria-pressed="true"]:hover {
  background: var(--terracotta-dark);
  border-color: var(--terracotta-dark);
}

.js .reveal {
  opacity: 0;
  transform: translateY(22px);
  transition: opacity 0.7s ease, transform 0.7s cubic-bezier(0.2, 0.7, 0.2, 1);
}

.js .reveal.is-visible {
  opacity: 1;
  transform: none;
}

/* Header */

.site-header {
  position: sticky;
  top: 0;
  z-index: 60;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 14px var(--gutter);
  background: rgba(245, 238, 226, 0.9);
  border-bottom: 1px solid var(--line);
  backdrop-filter: blur(14px);
  transition: box-shadow 0.25s ease, background 0.25s ease;
}

.site-header.is-scrolled {
  background: rgba(251, 247, 239, 0.96);
  box-shadow: 0 10px 30px rgba(20, 17, 13, 0.08);
}

.brand {
  flex: none;
  font-family: var(--serif);
  font-size: 1.55rem;
  font-weight: 600;
  letter-spacing: 0.2em;
  text-decoration: none;
}

.brand span {
  color: var(--terracotta);
}

.site-nav {
  display: flex;
  align-items: center;
  gap: clamp(16px, 2.4vw, 34px);
}

.site-nav a {
  position: relative;
  padding: 6px 0;
  color: var(--ink-soft);
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.18em;
  text-decoration: none;
  text-transform: uppercase;
}

.site-nav a::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 1px;
  background: var(--terracotta);
  transform: scaleX(0);
  transform-origin: left;
  transition: transform 0.25s ease;
}

.site-nav a:hover {
  color: var(--ink);
}

.site-nav a:hover::after {
  transform: scaleX(1);
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.cart-count {
  position: absolute;
  top: -4px;
  right: -4px;
  display: grid;
  place-items: center;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--terracotta);
  color: #fff;
  font-size: 0.64rem;
  font-weight: 700;
  line-height: 1;
}

.menu-toggle {
  display: none;
  padding: 10px 16px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: transparent;
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

/* Hero film */

.hero {
  position: relative;
  display: flex;
  align-items: flex-end;
  min-height: clamp(560px, 88vh, 820px);
  overflow: hidden;
  isolation: isolate;
  background: var(--ink-deep);
  color: var(--paper);
}

.hero-video {
  position: absolute;
  inset: 0;
  z-index: -2;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.hero-scrim {
  position: absolute;
  inset: 0;
  z-index: -1;
  background:
    radial-gradient(120% 90% at 78% 18%, rgba(20, 17, 13, 0) 0%, rgba(20, 17, 13, 0.28) 62%, rgba(20, 17, 13, 0.62) 100%),
    linear-gradient(180deg, rgba(20, 17, 13, 0.5) 0%, rgba(20, 17, 13, 0.18) 32%, rgba(20, 17, 13, 0.82) 100%);
}

.hero-content {
  position: relative;
  z-index: 1;
  max-width: 860px;
  padding: clamp(96px, 14vh, 150px) var(--gutter) clamp(88px, 11vw, 128px);
}

.hero .eyebrow {
  color: #ecd3a3;
}

.hero h1 {
  font-size: clamp(3rem, 7.4vw, 6.6rem);
  font-weight: 500;
  line-height: 0.96;
  letter-spacing: -0.02em;
}

.hero .lede {
  max-width: 52ch;
  margin-top: 24px;
  color: rgba(251, 247, 239, 0.86);
  font-size: clamp(1rem, 1.3vw, 1.14rem);
}

.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 32px;
}

.hero .button-primary {
  background: var(--paper);
  color: var(--ink);
}

.hero .button-primary:hover {
  background: var(--terracotta);
  color: var(--paper);
}

.hero .button-ghost {
  border-color: rgba(251, 247, 239, 0.55);
  color: var(--paper);
}

.hero .button-ghost:hover {
  border-color: var(--paper);
  background: rgba(251, 247, 239, 0.14);
}

.hero-caption {
  position: absolute;
  left: var(--gutter);
  bottom: 20px;
  margin: 0;
  color: rgba(251, 247, 239, 0.72);
  font-size: 0.66rem;
  letter-spacing: 0.2em;
  text-transform: uppercase;
}

.motion-toggle {
  position: absolute;
  right: var(--gutter);
  bottom: 58px;
  z-index: 2;
  padding: 10px 18px;
  border: 1px solid rgba(251, 247, 239, 0.45);
  border-radius: 999px;
  background: rgba(20, 17, 13, 0.48);
  color: var(--paper);
  font-size: 0.66rem;
  font-weight: 600;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  backdrop-filter: blur(8px);
  transition: background 0.2s ease, color 0.2s ease, border-color 0.2s ease;
}

.motion-toggle:hover {
  background: rgba(20, 17, 13, 0.72);
}

.motion-toggle[aria-pressed="true"] {
  background: var(--paper);
  border-color: var(--paper);
  color: var(--ink);
}

/* Marquee */

.marquee {
  overflow: hidden;
  padding: 14px 0;
  background: var(--ink);
  color: var(--cream);
}

.marquee-track {
  display: flex;
  gap: 44px;
  width: max-content;
  padding-right: 44px;
  white-space: nowrap;
  animation: marquee 30s linear infinite;
}

.marquee-track span {
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.22em;
  text-transform: uppercase;
}

@keyframes marquee {
  to {
    transform: translateX(-50%);
  }
}

@media (max-width: 920px) {
  .menu-toggle {
    display: inline-flex;
  }

  .site-nav {
    position: absolute;
    top: 100%;
    left: 0;
    right: 0;
    display: none;
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
    padding: 18px var(--gutter) 24px;
    background: var(--paper);
    border-bottom: 1px solid var(--line);
    box-shadow: 0 18px 40px rgba(20, 17, 13, 0.12);
  }

  .site-nav.is-open {
    display: flex;
  }

  .site-nav a {
    width: 100%;
    padding: 12px 0;
    font-size: 0.8rem;
  }

  .hero-content {
    padding-top: 110px;
  }
}

@media (max-width: 560px) {
  .brand {
    font-size: 1.25rem;
  }

  .motion-toggle {
    bottom: 54px;
  }

  .hero-caption {
    max-width: 60%;
    font-size: 0.6rem;
  }
}
"""

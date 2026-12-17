import { describe, expect, it } from "vitest";
import { presetPhase, webbMajorAxisAngle } from "../../src/orbit";
import { renderOrbit } from "../../src/renderer";

const scene = {
  phases: { earth: 0, moon: 0, webb: 0 },
  pointing: [0, 0, 1] as const,
};

describe("orbital month references", () => {
  it("blends Webb's major axis halfway between its original orientation and the orbit tangent", () => {
    expect(webbMajorAxisAngle(45) * 180 / Math.PI).toBeCloseTo(45, 10);
  });

  it("limits the tangent-based orientation experiment to compact cards", () => {
    const tangentScene = { ...scene, phases: { ...scene.phases, earth: 45 } };
    const compact = renderOrbit(tangentScene, "compact");
    const large = renderOrbit(tangentScene, "large");
    const compactAngle = Number(compact.match(/<ellipse[^>]*transform="rotate\(([-\d.]+)/)?.[1]);
    const largeAngle = Number(large.match(/<ellipse[^>]*transform="rotate\(([-\d.]+)/)?.[1]);

    expect(compactAngle).toBeCloseTo(webbMajorAxisAngle(45) * 180 / Math.PI, 10);
    expect(largeAngle).not.toBeCloseTo(compactAngle, 0);
  });

  it.each(["large", "compact"] as const)("renders the corrected labels in %s mode", (mode) => {
    const svg = renderOrbit(scene, mode);
    const monthGroup = svg.match(/<g class="orbit-months"[\s\S]*?<\/g>/)?.[0];

    expect(monthGroup).toBeDefined();
    expect(monthGroup).toContain('<text x="520" y="191" text-anchor="middle" opacity="1">October</text>');
    expect(monthGroup).toContain('<text x="520" y="512" text-anchor="middle" opacity="1">April</text>');
    expect(monthGroup).toContain(`<text x="112" y="346" text-anchor="middle" opacity="1">${mode === "compact" ? "Jan" : "January"}</text>`);
    expect(monthGroup).toContain(`<text x="${mode === "compact" ? 930 : 895}" y="346" text-anchor="middle" opacity="0">July</text>`);
    expect(monthGroup).not.toContain("November");
    expect(monthGroup).not.toContain("March");
  });

  it("keeps the existing synthetic phase geometry for the renamed presets", () => {
    expect(presetPhase("april").earth).toBe(270);
    expect(presetPhase("july").earth).toBe(0);
    expect(presetPhase("october").earth).toBe(90);
  });

  it("uses a separate Webb marker, pointing vector, and full legend in compact cards", () => {
    const pointingScene = { ...scene, pointing: [1, 0, 0] as const };
    const compact = renderOrbit(pointingScene, "compact");
    const large = renderOrbit(pointingScene, "large");

    expect(compact).toContain('class="webb-marker"');
    expect(compact).toContain('class="pointing-vector-shaft"');
    expect(compact).toContain('class="pointing-vector-head"');
    expect(compact).toContain('class="compact-legend"');
    expect(compact).toContain(">Webb</text>");
    expect(compact).toContain(">Pointing</text>");
    expect(compact).toContain('fill="#b56be6"');
    expect(compact).not.toContain('stroke="#effbff"');
    expect(compact).not.toContain('stroke="#f2e5ff"');
    expect(compact).not.toContain('class="marker-label">Webb</text>');

    expect(large).not.toContain('class="webb-marker"');
    expect(large).not.toContain('class="compact-legend"');
    expect(large).toContain('class="marker-label">Webb</text>');
  });

  it("moves toward-or-away feedback into the compact legend when the vector faces the viewer", () => {
    const compact = renderOrbit(scene, "compact");
    const large = renderOrbit(scene, "large");

    expect(compact).toContain(">Pointing</text>");
    expect(compact).toContain("⊙");
    expect(compact).not.toContain("⊙ toward");
    expect(large).toContain("⊙ toward");
  });

  it("keeps the original legend column and moves the new column away from the bodies", () => {
    const rightBodies = renderOrbit(scene, "compact");
    const leftBodies = renderOrbit({ ...scene, phases: { ...scene.phases, earth: 180 } }, "compact");

    expect(rightBodies).toContain('<circle cx="40" cy="482" r="11" fill="#f4d55b"/>');
    expect(rightBodies).toContain('d="M192 531 L203 542 L192 553 L181 542 Z"');
    expect(rightBodies).toContain('<text x="192" y="582" text-anchor="middle" fill="#b56be6" font-size="28">⊙</text>');
    expect(rightBodies).toContain('<text x="214" y="552" fill="#5de0ff">Webb</text>');
    expect(rightBodies).toContain('<text x="214" y="582" fill="#b56be6">Pointing</text>');
    expect(leftBodies).toContain('<circle cx="862" cy="482" r="11" fill="#f4d55b"/>');
    expect(leftBodies).toContain('d="M672 531 L683 542 L672 553 L661 542 Z"');
    expect(leftBodies).toContain('<text x="694" y="552" fill="#5de0ff">Webb</text>');
    expect(leftBodies).toContain('<text x="694" y="582" fill="#b56be6">Pointing</text>');
  });
});

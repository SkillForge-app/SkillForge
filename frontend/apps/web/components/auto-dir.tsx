import type { ComponentPropsWithoutRef, ElementType } from "react";

type AutoDirProps<T extends ElementType> = { as?: T } & Omit<
  ComponentPropsWithoutRef<T>,
  "as" | "dir"
>;

/**
 * Text from the Backend or the AI (questions, messages, skill names) can be English inside the
 * RTL page. `dir="auto"` gives it its own direction from its first strong character, so an
 * English question reads left to right with its "?" at the end. Render such text through this.
 */
export default function AutoDir<T extends ElementType = "span">({ as, ...props }: AutoDirProps<T>) {
  const Tag: ElementType = as ?? "span";
  return <Tag {...props} dir="auto" />;
}

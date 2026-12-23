import type { Reading } from "@/lib/api";

type Props = { reader: Reading["reader"] | undefined };

/** A muted sentence for the keyword reader. The server says which reader it
 *  is; until it has answered, nothing is shown, because saying nothing for a
 *  moment is better than saying the wrong thing. */
export function HowItIsRead({ reader }: Props) {
  if (reader !== "keywords") return null;
  return <> Messages are read by keyword matching for now; a language model comes later.</>;
}

/** With a model reading, the visitor's words leave this site. That is a
 *  caution, not a hint: foreground text, beside the field it is about. */
export function Caution({ reader }: Props) {
  if (reader !== "model") return null;
  return (
    <p className="text-foreground">
      What you type is read by a language model run by another company. Do not type real names, phone
      numbers or addresses.
    </p>
  );
}

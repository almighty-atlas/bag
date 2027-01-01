// Material Symbols (rounded, Apache-2.0), inlined at build time: nothing is loaded from Google.
import add from "@material-symbols/svg-400/rounded/add.svg?raw";
import alarm from "@material-symbols/svg-400/rounded/alarm.svg?raw";
import attach from "@material-symbols/svg-400/rounded/attach_file.svg?raw";
import calendar from "@material-symbols/svg-400/rounded/calendar_month.svg?raw";
import close from "@material-symbols/svg-400/rounded/close.svg?raw";
import copy from "@material-symbols/svg-400/rounded/content_copy.svg?raw";
import download from "@material-symbols/svg-400/rounded/download.svg?raw";
import open from "@material-symbols/svg-400/rounded/open_in_new.svg?raw";
import share from "@material-symbols/svg-400/rounded/share.svg?raw";
import paste from "@material-symbols/svg-400/rounded/content_paste.svg?raw";
import trash from "@material-symbols/svg-400/rounded/delete.svg?raw";
import document from "@material-symbols/svg-400/rounded/description.svg?raw";
import file from "@material-symbols/svg-400/rounded/draft.svg?raw";
import home from "@material-symbols/svg-400/rounded/home.svg?raw";
import image from "@material-symbols/svg-400/rounded/image.svg?raw";
import key from "@material-symbols/svg-400/rounded/key.svg?raw";
import label from "@material-symbols/svg-400/rounded/label.svg?raw";
import link from "@material-symbols/svg-400/rounded/link.svg?raw";
import logout from "@material-symbols/svg-400/rounded/logout.svg?raw";
import mail from "@material-symbols/svg-400/rounded/mail.svg?raw";
import more from "@material-symbols/svg-400/rounded/more_horiz.svg?raw";
import moreVertical from "@material-symbols/svg-400/rounded/more_vert.svg?raw";
import text from "@material-symbols/svg-400/rounded/notes.svg?raw";
import palette from "@material-symbols/svg-400/rounded/palette.svg?raw";
import search from "@material-symbols/svg-400/rounded/search.svg?raw";
import bag from "@material-symbols/svg-400/rounded/shopping_bag.svg?raw";
import starFilled from "@material-symbols/svg-400/rounded/star-fill.svg?raw";
import star from "@material-symbols/svg-400/rounded/star.svg?raw";

const ICONS = {
  copy, download, open, share, add, alarm, attach, bag, calendar, close, document, file, home, image, key, label, link, logout, mail, more,
  moreVertical, palette, paste, search, star, starFilled, text, trash,
};

export type IconName = keyof typeof ICONS;

/** Decorative: the control around it carries the name. */
export function Icon({ name }: { name: IconName }) {
  return <span class="md-icon" data-icon={name} aria-hidden="true" dangerouslySetInnerHTML={{ __html: ICONS[name] }} />;
}

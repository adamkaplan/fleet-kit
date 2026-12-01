// Fleet HUD mod entry: three panels in a row, refreshed with the loop helper.
const data = require("./data.js");
const caretakers = require("./caretakers.js");
const tiles = require("./tiles.js");
const inspector = require("./inspector.js");
const velocity = require("./velocity.js");

module.exports = function main(host) {
  let state = data.EMPTY;
  let selected = null;
  let tab = "Summary";
  const draw = () => host.render({
    type: "row",
    children: [
      caretakers.render(state),
      selected
        ? inspector.render(data.inspect(selected), tab, {
            back: () => { selected = null; draw(); },
            tab: (t) => { tab = t; draw(); },
          })
        : tiles.render(state, (id) => { selected = id; draw(); }),
      velocity.render(state),
    ],
  });
  host.loop(async () => { state = await data.load(host); draw(); }, data.REFRESH_MS);
  draw();
};

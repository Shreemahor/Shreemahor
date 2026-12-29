# Icon rules

Every project gets one object that shows what it is. Follow these rules and a new icon will match the old ones.

| Rule | Value |
|---|---|
| File | `projects/<name>/icon.png`, 512 x 512, transparent background |
| Source | `icon.svg` next to it. Edit this one, then export the PNG from it |
| Shape | One chunky object, about as wide as it is tall, touching at least three sides of the square |
| View | Straight from the front and upright, no perspective |
| Outline | `#1b1430`, 18 px around the outside and about 12 px between parts |
| Color | One main color per project, in three flat tones: base, darker for shadow, lighter for shine |
| Extras | White or cream, dark `#2c2548`, and gold `#ffc93c` for one small accent |
| Light | From the top left: shine at the top or left, shadow at the bottom or right |
| Don't | No gradients, glow, drop shadow, thin lines or small text |

Before keeping an icon, shrink it to 24 px. That is how small it can get on a phone, and it should still be recognizable.

`build.py` adds the glow from the icon's main color, a little stronger for better ranks. It also makes gaps inside
an icon's outline clickable, like the space under the robot arm.

## Colors in use

| Project | Object | Base | Shadow |
|---|---|---|---|
| so-arm101 | Robot arm holding a star | `#2fd3dc` | `#17a7b5` |
| fable-friend | Open storybook | `#8b45f0` | `#5a22b8` |
| object-identifier | Camera with an LCD | `#ff8a2a` | `#d95a12` |
| rawv | Magnifying glass over a sound wave | `#ff4f9a` | `#c21f6b` |
| data-arrays-java | Coffee mug on an array | `#6fdc4a` | `#3fa52a` |
| java-2d-arrays | Tic-tac-toe board | `#4a74ff` | `#2747c9` |

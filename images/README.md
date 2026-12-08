# Local UI Template Assets (`images/`)

This repository does **not** ship copyrighted game screenshots, sprites, or artwork. To run the state machine locally, capture your own PNG UI templates at your configured `BaseResolution` (default `1920x1080`) and place them in the folders below.

> All `images/*.png`, `images/**/*.png`, `images/*.jpg`, and `images/**/*.jpg` files are gitignored so local captures are never committed.

## Expected Subfolders

### Multi-variant UI state templates
Each folder holds one or more PNG variants matched by `macro.py` (`foldername_01.png`, `foldername_02.png`, ...):

| Subfolder | Purpose |
|---|---|
| `close_button/` | Close-dialog button variants |
| `fast_forward/` | Fast-forward / speed-up button variants |
| `grey_buttons/` | Disabled / greyed-out button states used as negative checks |
| `have_gifts/` | Present-box badge indicating unclaimed gifts |
| `left_arrow/` | Banner navigation left-arrow variants |
| `ok_button/` | Confirmation `OK` button variants |
| `privacy/` | Privacy-policy prompt variants |
| `scout_again/` | Repeat-scout button variants |
| `scout_banner/` | Generic scout banner header variants |
| `specific_banner/` | Target banner header variants |
| `tap_to_start/` | Title screen "Tap to Start" prompt variants |
| `tos/` | Terms-of-Service prompt variants |

### Targets & Runtime Captures

| Subfolder | Purpose |
|---|---|
| `target/` | User-supplied card/icon templates to detect on pull result screens. Filename suffix auto-assigns tier (`_SS.png`, `_S.png`, `_A.png`, `_B.png`; defaults to `B`), e.g. `card_example_SS.png`. |
| `pull_result/` | Runtime output directory where `macro.py` saves temporary pull screenshots and highlighted match images for webhook alerts. |

## Expected Single-File Templates (`images/*.png`)

`macro.py` also references these standalone template filenames directly under `images/`:

- `I_agree_button.png`, `birthdate_input_field.png`, `black_screen.png`, `cancel_button.png`
- `change_region_button.png`, `close_button.png`, `collect_all_button.png`, `delete_user_data_button.png`
- `first.png`, `love_banner.png`, `name_input_field.png`, `purchase_full.png`
- `register_button.png`, `reset_user_data_button.png`, `scout.png`, `scout_again_button.png`
- `scout_button.png`, `skip_button.png`, `three_lines_button.png`, `to_title_screen_button.png`
- `view_button.png`

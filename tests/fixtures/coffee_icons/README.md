# Reference coffee icons

`tests/test_brand.py` checks that the Ignition cup is clearly a different shape from the two stock coffee
icons people know best, and that its colours stay far from the Java logo's steam. The files are unmodified
copies:

- `fontawesome-mug-hot.svg`: Font Awesome Free 7.3.1, solid `mug-hot`, by Fonticons, Inc.
  (https://fontawesome.com), licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).
- `material-symbols-coffee-fill.svg`: Material Symbols (outlined, weight 400, filled) `coffee`, by Google,
  from the `@material-symbols/svg-400` package 0.49.0, licensed under the Apache License 2.0
  (`material-symbols-LICENSE.txt`).
- `previous-ignition-cup.svg`: the cup of the Ignition mark before this one (commit 909829c). It matched
  `mug-hot` closely; the test checks that the comparison still catches it.
- `devicon-java-original.svg`: the Java logo as packaged by devicon (https://devicon.dev, `icons/java/
  java-original.svg`), licensed under the MIT License. Java is a trademark of Oracle; the file is here only
  so the test can compare colours with it.

# Vendored code

`keybert/` is KeyBERT 0.9.0 by Maarten Grootendorst (MIT licence, see `keybert/LICENSE`),
https://github.com/MaartenGr/KeyBERT — copied here unchanged except:

- `__version__` is set directly (the package isn't pip-installed);
- the flair / gensim / spaCy / USE / HF-transformers backends are removed.

Why vendored: `pip install keybert` always pulls in sentence-transformers + PyTorch
(several GB, too big for Streamlit Community Cloud). KeyBERT's own docs suggest
`pip install keybert --no-deps model2vec` for a light install, which a requirements.txt
can't express. Here it runs on Model2Vec (`model2vec` in requirements.txt).

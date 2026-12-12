from setuptools import setup, find_packages

setup(
    name="human-benchmarker",
    version="0.1.0",
    description="Ecommerce neural benchmarker using TRIBE v2",
    packages=find_packages(),
    python_requires=">=3.11",
    install_requires=[
        "nilearn>=0.11.0",
        "nibabel>=5.0.0",
        "playwright>=1.40.0",
        "plotly>=5.18.0",
        "matplotlib>=3.8.0",
        "Pillow>=10.0.0",
        "numpy>=1.26.0",
        "pandas>=2.1.0",
        "tqdm>=4.66.0",
    ],
    extras_require={
        "suggest": ["anthropic>=0.40.0"],
    },
)

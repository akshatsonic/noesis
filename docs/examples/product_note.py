"""Example code evidence for the provided product ontology.

Product: Atlas
name: Atlas
dependsOn: Search

These explicit declarations exercise ontology mapping alongside searchable code.
"""


def search_products(query, products):
    return [product for product in products if query.casefold() in product.casefold()]

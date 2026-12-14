use proc_macro::TokenStream;
use quote::quote;
use syn::{parse_macro_input, Data, DeriveInput, Fields};

#[proc_macro_derive(Describe)]
pub fn derive_describe(input: TokenStream) -> TokenStream {
    let input = parse_macro_input!(input as DeriveInput);
    let name = &input.ident;

    let fields = match &input.data {
        Data::Struct(data_struct) => match &data_struct.fields {
            Fields::Named(fields_named) => &fields_named.named,
            _ => panic!("Describe only supports structs with named fields"),
        },
        _ => panic!("Describe can only be derived for structs"),
    };

    let field_descriptions = fields.iter().map(|field| {
        let field_ident = field
            .ident
            .as_ref()
            .expect("named field must have an ident");
        quote! {
            format!("{}: {:?}", stringify!(#field_ident), self.#field_ident)
        }
    });

    let expanded = quote! {
        impl Describe for #name {
            fn describe(&self) -> String {
                let fields: Vec<String> = vec![#(#field_descriptions),*];
                if fields.is_empty() {
                    format!("{} {{}}", stringify!(#name))
                } else {
                    format!("{} {{ {} }}", stringify!(#name), fields.join(", "))
                }
            }
        }
    };

    TokenStream::from(expanded)
}

// Example Test
//#[test]
//fn test_example() {
//    #[derive(Describe)]
//    struct Person {
//        name: String,
//        age: u32,
//    }
//
//    let person = Person {
//        name: "Alice".to_string(),
//        age: 30,
//    };
//
//    assert_eq!(person.describe(), "Person { name: \"Alice\", age: 30 }");
//}
